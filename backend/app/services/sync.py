"""Réconciliation VPS <-> MikroTik (exécutée par le worker et à la demande).

- Met à jour l'état du routeur (en ligne, version, CPU, clients actifs).
- Détecte les 1res connexions (commentaire posé par le script on-login) -> voucher actif + vente.
- Détecte les codes supprimés par le scheduler d'expiration du routeur -> voucher expiré.
- Filet de sécurité : supprime un code dont l'expiration est dépassée ou le quota épuisé.
- Réessaie l'envoi des codes qui n'ont pas pu être poussés (routeur hors ligne).
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..mikrotik.base import RouterError
from ..mikrotik.factory import get_driver
from ..models import Plan, Router, Sale, Voucher, VoucherStatus, utcnow
from .vouchers import ensure_profiles, ensure_router_scripts, push_vouchers

log = logging.getLogger("hitprospot.sync")
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
GRACE = timedelta(minutes=2)
SCRIPTS_CHECK_EVERY = timedelta(minutes=30)
# Une date routeur antérieure à 2024 signifie une horloge non synchronisée (pas de pile RTC
# sur le hAP ax² : après une coupure de courant l'heure repart de 1970 jusqu'au NTP).
MIN_PLAUSIBLE = datetime(2024, 1, 1, tzinfo=timezone.utc)


def parse_comment(comment: str) -> dict[str, str]:
    out = {}
    for part in (comment or "").split("|"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def parse_router_datetime(value: str, tz: str, today: datetime | None = None) -> datetime | None:
    """Analyse une date RouterOS ("2026-12-20 22:31:20", "dec/20/2026 22:31:20", "22:31:20")."""
    if not value:
        return None
    try:
        zone = ZoneInfo(tz or "UTC")
    except Exception:
        zone = timezone.utc
    value = value.strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})$", value)
    if m:
        y, mo, d, h, mi, s = map(int, m.groups())
        return datetime(y, mo, d, h, mi, s, tzinfo=zone).astimezone(timezone.utc)
    m = re.match(r"^([a-z]{3})/(\d{2})/(\d{4}) (\d{2}):(\d{2}):(\d{2})$", value.lower())
    if m and m.group(1) in MONTHS:
        mo = MONTHS[m.group(1)]
        d, y, h, mi, s = int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)), int(m.group(6))
        return datetime(y, mo, d, h, mi, s, tzinfo=zone).astimezone(timezone.utc)
    m = re.match(r"^(\d{2}):(\d{2}):(\d{2})$", value)
    if m:
        base = (today or datetime.now(zone)).astimezone(zone)
        h, mi, s = map(int, m.groups())
        dt = base.replace(hour=h, minute=mi, second=s, microsecond=0)
        if dt < base - timedelta(minutes=1):
            dt += timedelta(days=1)
        return dt.astimezone(timezone.utc)
    return None


def plausible(dt: datetime | None, now: datetime) -> datetime | None:
    if dt is None or dt < MIN_PLAUSIBLE or dt > now + timedelta(days=1):
        return None
    return dt


def epoch(value: str | None, now: datetime) -> datetime | None:
    try:
        return plausible(datetime.fromtimestamp(int(value), timezone.utc), now) if value else None
    except (ValueError, OverflowError, OSError):
        return None


def _maintain_router(db: Session, router: Router, drv, now: datetime) -> None:
    """Toutes les 30 min : réinstalle les scripts d'expiration et les profils (routeur réinitialisé,
    installation mise à jour depuis une version précédente...)."""
    last = (router.stats or {}).get("scripts_checked_at")
    if last and now - datetime.fromisoformat(last) < SCRIPTS_CHECK_EVERY:
        return
    try:
        ensure_router_scripts(drv)
        for plan in db.execute(select(Plan).where(Plan.is_active.is_(True))).scalars():
            ensure_profiles(db, drv, router, plan)
        router.stats = {**(router.stats or {}), "scripts_checked_at": now.isoformat()}
    except RouterError as e:
        log.warning("%s : maintenance des scripts impossible : %s", router.name, e)


_MAC = re.compile(r"([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})")
_IP = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")


def _classify(message: str) -> str | None:
    m = message.lower()
    if "login failed" not in m:
        return None
    if "mac" in m:
        return "mac_mismatch"  # code lié à un autre appareil (anti-partage)
    if "limit" in m or "uptime" in m or "traffic" in m:
        return "limit_reached"
    if "already" in m or "shared" in m or "no more sessions" in m:
        return "too_many_devices"
    return "login_failed"


def collect_security_events(db: Session, router: Router, drv) -> int:
    """Journalise les tentatives refusées (journal hotspot) et la détection de partage (TTL)."""
    from ..models import SecurityEvent

    found: list[tuple[str, dict]] = []
    try:
        for e in drv.hotspot_log():
            kind = _classify(e.get("message", ""))
            if not kind:
                continue
            msg = e["message"]
            code = msg.split(" ", 1)[0].strip("-> ").split("(")[0] if not msg.startswith("->") else ""
            mm, mi = _MAC.search(msg), _IP.search(msg)
            mac, ip = (mm.group(1) if mm else ""), (mi.group(1) if mi else "")
            found.append((f"log:{e.get('time', '')}:{msg}"[:128], {"kind": kind, "code": code[:32], "mac": mac, "ip": ip, "message": msg}))
        for a in drv.address_list("hps-tethering"):
            day = utcnow().strftime("%Y%m%d")
            found.append((f"ttl:{a['address']}:{day}", {"kind": "tethering", "ip": a["address"],
                                                         "message": "TTL décrémenté : partage de connexion probable"}))
    except RouterError as e:
        log.debug("%s : journal de sécurité indisponible : %s", router.name, e)
        return 0
    if not found:
        return 0
    keys = {k for k, _ in found}
    existing = set(db.execute(select(SecurityEvent.dedup_key).where(SecurityEvent.router_id == router.id,
                                                                     SecurityEvent.dedup_key.in_(keys))).scalars())
    added = 0
    for key, data in found:
        if key in existing:
            continue
        existing.add(key)
        db.add(SecurityEvent(router_id=router.id, dedup_key=key, **data))
        added += 1
    return added


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def record_sale(db: Session, v: Voucher, channel: str | None = None, payment_id: int | None = None) -> Sale | None:
    """Vente initiale d'un code (une seule par code ; les renouvellements ont leur propre vente)."""
    if db.execute(select(Sale.id).where(Sale.voucher_id == v.id, Sale.renewal_id.is_(None))).first():
        return None
    commission = Decimal("0")
    if v.reseller_id:
        from .resellers import on_sale

        commission = on_sale(db, v, v.plan_id)
    sale = Sale(
        voucher_id=v.id,
        plan_id=v.plan_id,
        router_id=v.router_id,
        reseller_id=v.reseller_id,
        channel=channel or ("reseller" if v.reseller_id else "cash"),
        amount_htg=v.price_htg,
        amount_usd=v.price_usd,
        commission_htg=commission,
        payment_id=payment_id,
    )
    db.add(sale)
    return sale


def sync_router(db: Session, router: Router) -> dict:
    from .locks import router_lock

    with router_lock(router.id):
        from .renewals import apply_pending

        apply_pending(db, router)
        return _sync_router(db, router)


def _sync_router(db: Session, router: Router) -> dict:
    report = {"router": router.name, "online": False, "activated": 0, "expired": 0, "removed": 0, "pushed": 0, "fup": 0, "error": ""}
    try:
        drv = get_driver(db, router)
    except RouterError as e:
        router.online, router.last_error = False, str(e)
        db.commit()
        report["error"] = str(e)
        return report

    try:
        info = drv.system_info()
        users = {u.name: u for u in drv.list_users()}
        active = drv.list_active()
    except RouterError as e:
        router.online, router.last_error = False, str(e)
        db.commit()
        drv.close()
        report["error"] = str(e)
        return report

    now = utcnow()
    router.online = True
    router.last_seen_at = now
    router.last_error = ""
    active_by_user: dict[str, list] = {}
    for a in active:
        active_by_user.setdefault(a.user, []).append(a)
    router.stats = {
        **info,
        "active_count": len(active),
        "hotspot_users": len(users),
        "rx_bytes": sum(a.bytes_in for a in active),
        "tx_bytes": sum(a.bytes_out for a in active),
        "synced_at": now.isoformat(),
        "scripts_checked_at": (router.stats or {}).get("scripts_checked_at"),
    }
    report["online"] = True

    _maintain_router(db, router, drv, now)
    from .roaming import cleanup_stale

    cleanup_stale(db, router, drv, users)
    collect_security_events(db, router, drv)
    try:
        from .wan import collect

        collect(db, router, drv, now)
    except RouterError as e:  # la supervision ne doit jamais bloquer la synchro des codes
        db.rollback()
        log.warning("supervision WAN %s : %s", router.name, e)
    plans = {p.id: p for p in db.execute(select(Plan)).scalars()}
    vouchers = db.execute(
        select(Voucher).where(
            Voucher.router_id == router.id,
            Voucher.status.in_([VoucherStatus.new, VoucherStatus.active, VoucherStatus.disabled]),
        )
    ).scalars().all()

    to_remove: list[Voucher] = []
    to_push: list[Voucher] = []
    to_fup: list[tuple[Voucher, Plan]] = []
    for v in vouchers:
        u = users.get(v.code)
        plan = plans.get(v.plan_id)
        if u is None:
            if not v.pushed:
                if v.status == VoucherStatus.new:
                    to_push.append(v)
                continue
            if v.status == VoucherStatus.active or v.first_login_at:
                v.status = VoucherStatus.expired  # supprimé par le routeur (ancienne version des scripts)
                report["expired"] += 1
            else:
                v.status = VoucherStatus.deleted
                v.pushed = False
                v.push_error = "absent du routeur"
            continue

        v.bytes_in, v.bytes_out, v.uptime_seconds = u.bytes_in, u.bytes_out, u.uptime_seconds
        sessions = active_by_user.get(v.code, [])
        if sessions:
            v.last_mac = sessions[0].mac
        elif u.mac:
            v.last_mac = u.mac
        meta = parse_comment(u.comment)
        tz = "UTC" if meta.get("tz") == "UTC" else router.timezone
        v.bound_mac = meta.get("mac", "")[:32]
        if "first" in meta and not v.first_login_at:
            # horloge du routeur non fiable (1970...) : on retient l'heure du VPS
            v.first_login_at = plausible(parse_router_datetime(meta["first"], tz), now) or now
        exp = epoch(meta.get("xts"), now) or (plausible(parse_router_datetime(meta["exp"], tz), now) if "exp" in meta else None)
        if exp and (not v.expires_at or v.expires_at != exp):
            v.expires_at = exp
        if (v.first_login_at or sessions) and v.status == VoucherStatus.new:
            v.status = VoucherStatus.active
            v.first_login_at = v.first_login_at or now
            if not v.expires_at and plan and plan.validity_seconds:
                v.expires_at = v.first_login_at + timedelta(seconds=plan.validity_seconds)
            record_sale(db, v)
            report["activated"] += 1

        # Expiré par le routeur (script hps-expire) : historique conservé sur le MikroTik même
        # si le VPS était injoignable. On enregistre (vente comprise) puis on nettoie le routeur.
        if "expired" in meta and u.disabled:
            if v.status != VoucherStatus.expired:
                v.status = VoucherStatus.expired
                report["expired"] += 1
            to_remove.append(v)
            continue

        exhausted = False
        if plan and plan.data_limit_bytes and v.used_bytes >= plan.data_limit_bytes:
            exhausted = True
        if plan and plan.uptime_limit_seconds and v.used_uptime >= plan.uptime_limit_seconds:
            exhausted = True
        if v.expires_at and now > _aware(v.expires_at) + GRACE:
            exhausted = True
        if exhausted and v.status in (VoucherStatus.active, VoucherStatus.new) and v.first_login_at:
            to_remove.append(v)
        elif plan and plan.fup_bytes:
            # usage raisonnable : le profil réduit est appliqué par le routeur (hps-renew remet le normal)
            v.fup_applied = u.profile == plan.fup_profile_name
            if not v.fup_applied and u.profile == plan.profile_name and v.used_bytes >= plan.fup_bytes:
                to_fup.append((v, plan))

    db.commit()  # l'activation / la vente est enregistrée AVANT tout nettoyage du routeur
    for v in to_remove:
        try:
            drv.remove_user(v.code)
            if v.status != VoucherStatus.expired:
                v.status = VoucherStatus.expired
            report["removed"] += 1
        except RouterError as e:
            log.warning("suppression %s impossible: %s", v.code, e)
    ensured: set[int] = set()
    for v, plan in to_fup:
        try:
            if plan.id not in ensured:
                ensure_profiles(db, drv, router, plan)
                ensured.add(plan.id)
            drv.set_user_profile(v.code, plan.fup_profile_name)
            drv.kick_user(v.code)  # reconnexion automatique (cookie MAC) avec le débit réduit
            v.fup_applied = True
            report["fup"] += 1
        except RouterError as e:
            log.warning("usage raisonnable %s impossible: %s", v.code, e)
    db.commit()
    drv.close()

    if to_push:
        ok, _ = push_vouchers(db, router, to_push[:500])
        report["pushed"] = ok
    db.commit()
    return report


def sync_all(db: Session) -> list[dict]:
    out = []
    for r in db.execute(select(Router).where(Router.is_enabled.is_(True))).scalars().all():
        try:
            out.append(sync_router(db, r))
        except Exception as e:  # ne jamais bloquer les autres routeurs
            db.rollback()
            log.exception("sync %s", r.name)
            out.append({"router": r.name, "online": False, "error": str(e)})
    return out
