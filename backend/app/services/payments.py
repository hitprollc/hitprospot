"""Paiements en ligne : création, confirmation transactionnelle et réconciliation.

Garanties :
- un paiement confirmé donne droit à UN SEUL code Wi-Fi (verrou de ligne + contrainte
  d'unicité payments.voucher_id) ;
- le passage à « payé », la création du code et l'enregistrement de la vente se font dans la
  MÊME transaction : impossible d'avoir un paiement payé sans code (sauf données antérieures,
  rattrapées par reconcile()) ;
- deux retours / callbacks simultanés sont sérialisés (SELECT ... FOR UPDATE sur PostgreSQL) ;
- une même transaction fournisseur ne peut pas confirmer deux commandes (index unique) ;
- chaque étape est journalisée dans payment_events.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Payment, PaymentEvent, PaymentStatus, Plan, Renewal, Router, Voucher, VoucherStatus, utcnow
from ..payments.base import VerifyResult
from .sync import record_sale
from .vouchers import create_batch_records, push_vouchers

log = logging.getLogger("hitprospot.payments")


def new_order_id() -> str:
    # 64 bits aléatoires : la référence de commande n'est pas devinable
    return "HPS" + utcnow().strftime("%y%m%d") + secrets.token_hex(8).upper()


def log_event(db: Session, payment_id: int, event: str, **detail) -> None:
    db.add(PaymentEvent(payment_id=payment_id, event=event, detail={k: str(v)[:500] for k, v in detail.items()}))


def record_error(db: Session, payment_id: int, event: str, error: Exception | str) -> None:
    """Journalise une erreur dans une transaction propre (après rollback)."""
    try:
        db.rollback()
        log_event(db, payment_id, event, error=error)
        db.commit()
    except Exception:  # pragma: no cover - la journalisation ne doit jamais masquer l'erreur
        db.rollback()
        log.exception("journalisation du paiement %s", payment_id)


def create_payment(db: Session, provider: str, plan: Plan, router: Router, currency: str, phone: str = "",
                   renew_voucher: Voucher | None = None, promo=None, discount: Decimal = Decimal("0")) -> Payment:
    amount = Decimal(plan.price_htg if currency == "HTG" else plan.price_usd) - discount
    p = Payment(
        provider=provider,
        order_id=new_order_id(),
        amount=amount,
        currency=currency,
        plan_id=plan.id,
        router_id=router.id,
        payer_phone=phone,
        access_token=secrets.token_urlsafe(24),
        renew_voucher_id=renew_voucher.id if renew_voucher else None,
        promo_id=promo.id if promo else None,
        discount=discount,
    )
    db.add(p)
    db.flush()
    log_event(db, p.id, "created", provider=provider, amount=amount, currency=currency,
              **({"promo": promo.code, "discount": discount} if promo else {}))
    db.commit()
    return p


def _locked(db: Session, payment_id: int) -> Payment:
    """Relit le paiement en posant un verrou de ligne jusqu'à la fin de la transaction."""
    return db.execute(
        select(Payment).where(Payment.id == payment_id).with_for_update().execution_options(populate_existing=True)
    ).scalar_one()


def _issue_voucher(db: Session, p: Payment) -> Voucher:
    """Crée le code du paiement (dans la transaction courante, verrou déjà posé)."""
    plan, router = db.get(Plan, p.plan_id), db.get(Router, p.router_id)
    _, vouchers = create_batch_records(
        db, plan=plan, router=router, quantity=1, created_by=None, code_length=8, charset="digits",
        note=f"Paiement {p.provider} {p.order_id}",
    )
    v = vouchers[0]
    # le prix encaissé fait foi (le forfait a pu changer de prix depuis la commande)
    if p.currency == "HTG":
        v.price_htg = p.amount
    else:
        v.price_usd = p.amount
    p.voucher_id = v.id
    record_sale(db, v, channel=p.provider, payment_id=p.id)
    return v


def _renewal_of(db: Session, p: Payment) -> Renewal | None:
    return db.execute(select(Renewal).where(Renewal.payment_id == p.id)).scalar_one_or_none()


def _delivered(db: Session, p: Payment) -> bool:
    return bool(p.voucher_id) or (bool(p.renew_voucher_id) and _renewal_of(db, p) is not None)


def _deliver(db: Session, p: Payment) -> None:
    """Remet ce que le client a payé : un nouveau code, ou le renouvellement de son code."""
    from .promos import count_use

    count_use(db, p)
    if p.renew_voucher_id:
        from .renewals import create_renewal

        v, plan = db.get(Voucher, p.renew_voucher_id), db.get(Plan, p.plan_id)
        amount = {"amount_htg": p.amount, "amount_usd": Decimal("0")} if p.currency == "HTG" else \
            {"amount_htg": Decimal("0"), "amount_usd": p.amount}
        create_renewal(db, v, plan, channel=p.provider, payment=p, note=f"Paiement {p.provider} {p.order_id}", **amount)
    else:
        _issue_voucher(db, p)


def _send_code(db: Session, p: Payment) -> None:
    """WhatsApp au client (si activé) ; jamais bloquant pour la remise du code."""
    from .notify import send_customer_code

    try:
        vid = p.renew_voucher_id or p.voucher_id
        v, plan = db.get(Voucher, vid) if vid else None, db.get(Plan, p.plan_id)
        if v and plan and p.payer_phone:
            send_customer_code(db, p.payer_phone, v, plan.name, renewed=bool(p.renew_voucher_id),
                               dedup_key=f"code:{p.order_id}")
    except Exception as e:  # réseau Meta, configuration : le code reste affiché sur la page de résultat
        db.rollback()
        log.warning("envoi WhatsApp du paiement %s : %s", p.order_id, e)


def _after_commit(db: Session, p: Payment) -> None:
    _after_commit_deliver(db, p)
    _send_code(db, p)


def _after_commit_deliver(db: Session, p: Payment) -> None:
    if p.renew_voucher_id:
        from .renewals import apply_now

        ren = _renewal_of(db, p)
        if ren and ren.status == "pending":
            try:
                apply_now(db, ren)
            except Exception as e:  # le worker réessaiera
                db.rollback()
                log.warning("renouvellement du paiement %s différé : %s", p.order_id, e)
    else:
        _push_after_commit(db, p.voucher_id)


def _push_after_commit(db: Session, voucher_id: int | None) -> None:
    """Envoie le code au routeur. En cas d'échec, la synchronisation du worker réessaiera."""
    if not voucher_id:
        return
    v = db.get(Voucher, voucher_id)
    if not v or v.pushed:
        return
    try:
        push_vouchers(db, v.router, [v])
    except Exception as e:  # routeur hors ligne, etc.
        db.rollback()
        log.warning("envoi du code %s différé : %s", v.code, e)


def fulfill(db: Session, payment: Payment, result: VerifyResult, keep_pending: bool = False) -> Payment:
    """Applique le résultat d'une vérification fournisseur. Idempotent et sûr en concurrence.

    keep_pending=True : un résultat « non payé » laisse la commande en attente (le client peut
    encore payer, ou la confirmation du fournisseur arrive plus tard) au lieu de l'échouer.
    """
    pid = payment.id
    db.commit()  # termine toute transaction en cours avant de poser le verrou
    p = _locked(db, pid)
    try:
        if p.status == PaymentStatus.paid:
            if not _delivered(db, p):  # payé sans code (données antérieures) : on rattrape
                _deliver(db, p)
                log_event(db, p.id, "voucher_recovered")
            db.commit()
            _after_commit(db, p)
            return p
        if result.raw:
            p.raw = {**(p.raw or {}), **result.raw}
        if result.payer and not p.payer_phone:
            p.payer_phone = result.payer[:40]
        if result.paid and result.provider_reference:
            other = db.execute(select(Payment.id).where(
                Payment.provider == p.provider, Payment.provider_reference == result.provider_reference, Payment.id != p.id,
            )).first()
            if other:
                log_event(db, p.id, "reference_reused", reference=result.provider_reference, other_payment=other[0])
                db.commit()
                log.error("paiement %s : référence %s déjà utilisée", p.order_id, result.provider_reference)
                return p
        if result.provider_reference:
            p.provider_reference = result.provider_reference
        if not result.paid:
            if not keep_pending and p.status == PaymentStatus.pending:
                p.status = PaymentStatus.failed
            log_event(db, p.id, "not_paid", keep_pending=keep_pending)
            db.commit()
            return p
        # Paiement confirmé par le fournisseur (même si la commande avait été abandonnée entre-temps :
        # l'argent est encaissé, le client a droit à son code).
        previous = p.status
        p.status = PaymentStatus.paid
        p.completed_at = utcnow()
        _deliver(db, p)
        log_event(db, p.id, "paid", reference=p.provider_reference, previous=previous.value,
                  renewal=bool(p.renew_voucher_id))
        db.commit()
    except Exception as e:
        record_error(db, pid, "fulfill_error", e)
        raise
    _after_commit(db, p)
    return p


AUTO_CHECK_WINDOW = timedelta(hours=2)
AUTO_CHECK_EVERY = timedelta(minutes=2)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def check_pending(db: Session) -> int:
    """Revérifie les paiements automatiques en attente (client qui a fermé la page avant le retour)."""
    from ..payments.registry import get_provider

    now = utcnow()
    paid = 0
    rows = db.execute(select(Payment).where(Payment.status == PaymentStatus.pending,
                                            Payment.created_at >= now - AUTO_CHECK_WINDOW)).scalars().all()
    for p in rows:
        prov = get_provider(p.provider, db)
        if not prov or prov.manual or p.provider == "demo" or not prov.operational or not prov.is_configured():
            continue
        if not p.provider_reference and p.provider != "moncash":
            continue
        last = (p.raw or {}).get("last_check")
        if last and now - _aware(datetime.fromisoformat(last)) < AUTO_CHECK_EVERY:
            continue
        p.raw = {**(p.raw or {}), "last_check": now.isoformat()}
        db.commit()
        try:
            fulfill(db, p, prov.verify(p, {}), keep_pending=True)
            paid += p.status == PaymentStatus.paid
        except Exception as e:  # réseau / fournisseur indisponible : on réessaiera
            record_error(db, p.id, "verify_error", e)
    # après 24 h, une commande automatique jamais payée est abandonnée
    for p in db.execute(select(Payment).where(Payment.status == PaymentStatus.pending,
                                              Payment.created_at < now - timedelta(hours=24))).scalars():
        prov = get_provider(p.provider, db)
        if prov and not prov.manual:
            p.status = PaymentStatus.cancelled
            log_event(db, p.id, "expired")
    db.commit()
    return paid


def reconciliation_report(db: Session) -> dict:
    """Anomalies à surveiller (affichées dans Paiements en ligne > Réconciliation)."""
    paid_no_voucher = [p for p in db.execute(select(Payment).where(Payment.status == PaymentStatus.paid,
                                                                    Payment.voucher_id.is_(None))).scalars()
                       if not _delivered(db, p)]
    renewals_pending = db.execute(select(Renewal).where(Renewal.status.in_(["pending", "failed"]))
                                  .order_by(Renewal.id)).scalars().all()
    not_pushed = db.execute(
        select(Payment, Voucher).join(Voucher, Voucher.id == Payment.voucher_id)
        .where(Payment.status == PaymentStatus.paid, Voucher.pushed.is_(False),
               Voucher.status == VoucherStatus.new)
    ).all()
    stale = db.execute(select(Payment).where(Payment.status == PaymentStatus.pending,
                                             Payment.created_at < utcnow() - timedelta(minutes=30))).scalars().all()
    errors = db.execute(select(PaymentEvent).where(PaymentEvent.event.in_(
        ["fulfill_error", "verify_error", "reference_reused", "create_error"]))
        .order_by(PaymentEvent.id.desc()).limit(50)).scalars().all()
    return {
        "paid_without_voucher": [{"id": p.id, "order_id": p.order_id, "provider": p.provider} for p in paid_no_voucher],
        "voucher_not_on_router": [{"id": p.id, "order_id": p.order_id, "code": v.code, "error": v.push_error}
                                  for p, v in not_pushed],
        "renewals_pending": [{"id": r.id, "voucher_id": r.voucher_id, "status": r.status, "attempts": r.attempts,
                              "error": r.error, "created_at": r.created_at.isoformat()} for r in renewals_pending],
        "stale_pending": [{"id": p.id, "order_id": p.order_id, "provider": p.provider,
                           "created_at": p.created_at.isoformat()} for p in stale],
        "recent_errors": [{"payment_id": e.payment_id, "event": e.event, "detail": e.detail,
                           "created_at": e.created_at.isoformat()} for e in errors],
    }


def reconcile(db: Session) -> dict:
    """Rattrape automatiquement les paiements confirmés sans code et renvoie les codes non poussés."""
    out = {"recovered": 0, "pushed": 0, "errors": 0}
    for (pid,) in db.execute(select(Payment.id).where(Payment.status == PaymentStatus.paid,
                                                      Payment.voucher_id.is_(None))).all():
        try:
            db.commit()
            p = _locked(db, pid)
            if p.status == PaymentStatus.paid and not _delivered(db, p):
                _deliver(db, p)
                log_event(db, p.id, "voucher_recovered")
                db.commit()
                out["recovered"] += 1
                _after_commit(db, p)
            else:
                db.commit()
        except Exception as e:
            out["errors"] += 1
            record_error(db, pid, "fulfill_error", e)
    for p, v in db.execute(
        select(Payment, Voucher).join(Voucher, Voucher.id == Payment.voucher_id)
        .where(Payment.status == PaymentStatus.paid, Voucher.pushed.is_(False), Voucher.status == VoucherStatus.new)
    ).all():
        _push_after_commit(db, v.id)
        out["pushed"] += bool(db.get(Voucher, v.id).pushed)
    return out
