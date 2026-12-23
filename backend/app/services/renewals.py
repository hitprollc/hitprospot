"""Renouvellement des forfaits : le client garde son code.

Deux temps :
1. create_renewal() enregistre le renouvellement ET sa vente dans la transaction de l'appelant
   (paiement confirmé, vente au comptoir, geste commercial). Rien n'est perdu si le routeur est
   hors ligne.
2. apply_now() / apply_pending() l'appliquent sur le MikroTik (script hps-renew) sous le verrou
   du routeur. En cas d'échec, il reste « pending » et le worker réessaie à chaque synchro.

Effet sur le routeur :
- code en cours : l'échéance est repoussée de la validité du forfait (à partir de maintenant
  si elle est déjà dépassée), le scheduler d'expiration est recréé ;
- code expiré (encore présent ou déjà nettoyé du routeur) : il redevient utilisable, le
  décompte reprend à la prochaine connexion ;
- code jamais utilisé : la durée achetée s'ajoute, comptée à la 1re connexion.
Le profil (vitesse) et les limites (quota, temps cumulé) du forfait choisi sont appliqués.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..mikrotik.base import RouterError
from ..mikrotik.factory import get_driver
from ..models import Payment, Plan, Renewal, Reseller, Router, Sale, User, Voucher, VoucherStatus, utcnow
from .locks import router_lock
from .vouchers import ensure_profiles, ensure_router_scripts, user_spec

log = logging.getLogger("hitprospot.renewals")
RENEWABLE = (VoucherStatus.new, VoucherStatus.active, VoucherStatus.expired)
MAX_ATTEMPTS_BEFORE_FAILED = 200  # ~ plusieurs heures de routeur hors ligne : reste visible comme « échec »


class RenewalError(ValueError):
    pass


def check_renewable(v: Voucher | None, plan: Plan | None) -> None:
    if not v or v.status not in RENEWABLE:
        raise RenewalError("Code introuvable ou non renouvelable (supprimé ou désactivé)")
    if not plan or not plan.is_active:
        raise RenewalError("Forfait invalide ou inactif")
    if not (plan.validity_seconds or plan.data_limit_bytes or plan.uptime_limit_seconds):
        raise RenewalError("Ce forfait n'a ni durée ni limite : il ne peut pas servir à renouveler")


def create_renewal(db: Session, v: Voucher, plan: Plan, *, channel: str, user: User | None = None,
                   reseller: Reseller | None = None, payment: Payment | None = None,
                   amount_htg: Decimal | None = None, amount_usd: Decimal | None = None,
                   record_sale: bool = True, note: str = "") -> Renewal:
    """Enregistre le renouvellement (+ vente, + mouvement revendeur) sans commit."""
    check_renewable(v, plan)
    ren = Renewal(
        voucher_id=v.id, plan_id=plan.id, previous_plan_id=v.plan_id, previous_status=v.status.value,
        previous_expires_at=v.expires_at, validity_seconds=plan.validity_seconds,
        amount_htg=plan.price_htg if amount_htg is None else amount_htg,
        amount_usd=plan.price_usd if amount_usd is None else amount_usd,
        channel=channel, payment_id=payment.id if payment else None, reseller_id=reseller.id if reseller else None,
        user_id=user.id if user else None, note=note[:255],
    )
    db.add(ren)
    db.flush()
    if record_sale:
        commission = Decimal("0")
        if reseller:
            from .resellers import charge_renewal

            commission = charge_renewal(db, reseller, plan, v, ren, user)
        db.add(Sale(voucher_id=v.id, renewal_id=ren.id, plan_id=plan.id, router_id=v.router_id,
                    reseller_id=reseller.id if reseller else None, channel=channel,
                    amount_htg=ren.amount_htg, amount_usd=ren.amount_usd, commission_htg=commission,
                    payment_id=payment.id if payment else None))
    return ren


def _apply(db: Session, ren: Renewal, drv, router: Router) -> None:
    """Applique un renouvellement (verrou du routeur déjà posé, sans commit)."""
    v, plan = db.get(Voucher, ren.voucher_id), db.get(Plan, ren.plan_id)
    old = db.get(Plan, ren.previous_plan_id) if ren.previous_plan_id else None
    ensure_profiles(db, drv, router, plan)
    res = drv.renew_user(v.code, plan.validity_seconds, plan.profile_name, plan.uptime_limit_seconds,
                         plan.data_limit_bytes, old.validity_seconds if old else 0)
    if res == "unsynced":
        raise RouterError("horloge du routeur non synchronisée (NTP) : nouvel essai automatique")
    v.plan_id = plan.id
    v.fup_applied = False  # hps-renew remet le profil du forfait (débit normal)
    if res in ("absent", "reset"):
        if res == "absent":
            drv.add_user(user_spec(v, plan, router))
        v.status, v.first_login_at, v.expires_at = VoucherStatus.new, None, None
        v.pushed, v.push_error, v.bound_mac = True, "", v.bound_mac if res == "reset" else ""
        v.bytes_in = v.bytes_out = v.uptime_seconds = v.carried_bytes = v.carried_uptime = 0
        ren.mode = "repushed" if res == "absent" else "reset"
    elif res.startswith("extended="):
        v.expires_at = datetime.fromtimestamp(int(res.split("=", 1)[1]), tz=timezone.utc)
        v.bytes_in = v.bytes_out = v.uptime_seconds = v.carried_bytes = v.carried_uptime = 0
        ren.mode = "extended"
    else:
        ren.mode = "added"
    ren.status, ren.applied_at, ren.error = "applied", utcnow(), ""
    ren.new_expires_at = v.expires_at


def _failed(ren: Renewal, e: Exception) -> None:
    ren.attempts += 1
    ren.error = str(e)[:500]
    if ren.attempts >= MAX_ATTEMPTS_BEFORE_FAILED:
        ren.status = "failed"


def apply_pending(db: Session, router: Router) -> int:
    """Applique les renouvellements en attente d'un routeur (appelé par la synchro, sous verrou)."""
    pending = db.execute(select(Renewal).join(Voucher, Voucher.id == Renewal.voucher_id)
                         .where(Renewal.status == "pending", Voucher.router_id == router.id)
                         .order_by(Renewal.id)).scalars().all()
    if not pending:
        return 0
    done = 0
    try:
        drv = get_driver(db, router)
    except RouterError as e:
        for ren in pending:
            _failed(ren, e)
        db.commit()
        return 0
    try:
        ensure_router_scripts(drv)
        for ren in pending:
            try:
                _apply(db, ren, drv, router)
                done += 1
            except RouterError as e:
                _failed(ren, e)
            db.commit()
    finally:
        drv.close()
    return done


def apply_now(db: Session, ren: Renewal) -> Renewal:
    """Applique immédiatement (API). L'échec n'annule pas le renouvellement : il sera réessayé."""
    v = db.get(Voucher, ren.voucher_id)
    router = db.get(Router, v.router_id)
    db.commit()
    with router_lock(router.id):
        db.refresh(ren)
        if ren.status != "pending":
            return ren
        try:
            drv = get_driver(db, router)
            try:
                ensure_router_scripts(drv)
                _apply(db, ren, drv, router)
            finally:
                drv.close()
        except RouterError as e:
            _failed(ren, e)
            log.warning("renouvellement %s en attente : %s", ren.id, e)
        db.commit()
    return ren


def retry(db: Session, ren: Renewal) -> Renewal:
    if ren.status == "failed":
        ren.status, ren.attempts = "pending", 0
    return apply_now(db, ren)
