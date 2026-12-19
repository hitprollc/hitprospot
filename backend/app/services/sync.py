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
from ..models import Plan, Reseller, Router, Sale, Voucher, VoucherStatus, utcnow
from .vouchers import push_vouchers

log = logging.getLogger("hitprospot.sync")
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
GRACE = timedelta(minutes=2)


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


def record_sale(db: Session, v: Voucher, channel: str | None = None, payment_id: int | None = None) -> Sale | None:
    if db.execute(select(Sale.id).where(Sale.voucher_id == v.id)).first():
        return None
    commission = Decimal("0")
    if v.reseller_id:
        res = db.get(Reseller, v.reseller_id)
        if res:
            commission = (Decimal(v.price_htg) * Decimal(res.commission_percent) / 100).quantize(Decimal("0.01"))
            res.balance_htg = Decimal(res.balance_htg) + Decimal(v.price_htg) - commission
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
    report = {"router": router.name, "online": False, "activated": 0, "expired": 0, "removed": 0, "pushed": 0, "error": ""}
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
    }
    report["online"] = True

    plans = {p.id: p for p in db.execute(select(Plan)).scalars()}
    vouchers = db.execute(
        select(Voucher).where(
            Voucher.router_id == router.id,
            Voucher.status.in_([VoucherStatus.new, VoucherStatus.active, VoucherStatus.disabled]),
        )
    ).scalars().all()

    to_remove: list[Voucher] = []
    to_push: list[Voucher] = []
    for v in vouchers:
        u = users.get(v.code)
        plan = plans.get(v.plan_id)
        if u is None:
            if not v.pushed:
                if v.status == VoucherStatus.new:
                    to_push.append(v)
                continue
            if v.status == VoucherStatus.active or v.first_login_at:
                v.status = VoucherStatus.expired  # supprimé par le scheduler du routeur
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
        if "first" in meta and not v.first_login_at:
            v.first_login_at = parse_router_datetime(meta["first"], tz) or now
        if "exp" in meta and not v.expires_at:
            v.expires_at = parse_router_datetime(meta["exp"], tz)
        if (v.first_login_at or sessions) and v.status == VoucherStatus.new:
            v.status = VoucherStatus.active
            v.first_login_at = v.first_login_at or now
            if not v.expires_at and plan and plan.validity_seconds:
                v.expires_at = v.first_login_at + timedelta(seconds=plan.validity_seconds)
            record_sale(db, v)
            report["activated"] += 1

        exhausted = False
        if plan and plan.data_limit_bytes and (u.bytes_in + u.bytes_out) >= plan.data_limit_bytes:
            exhausted = True
        if plan and plan.uptime_limit_seconds and u.uptime_seconds >= plan.uptime_limit_seconds:
            exhausted = True
        if v.expires_at and now > v.expires_at + GRACE:
            exhausted = True
        if exhausted and v.status in (VoucherStatus.active, VoucherStatus.new) and v.first_login_at:
            to_remove.append(v)

    for v in to_remove:
        try:
            drv.remove_user(v.code)
            v.status = VoucherStatus.expired
            report["removed"] += 1
        except RouterError as e:
            log.warning("suppression %s impossible: %s", v.code, e)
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
