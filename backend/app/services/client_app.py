"""Application client (PWA servie sur /app, et la même dans le Play Store via une TWA)."""
from __future__ import annotations

import re
from datetime import timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Plan, Router, Voucher, VoucherStatus, utcnow
from .portal import login_url, plan_summary, price_label
from .settings_store import DEFAULTS

PACKAGE_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]*(\.[a-zA-Z][a-zA-Z0-9_]*)+$")
SHA_RE = re.compile(r"^([0-9A-F]{2}:){31}[0-9A-F]{2}$")


def validate_settings(value: dict) -> dict:
    out = {**DEFAULTS["client_app"], **{k: v for k, v in value.items() if k in DEFAULTS["client_app"]}}
    out["enabled"] = bool(out["enabled"])
    out["expiry_warning_minutes"] = int(out["expiry_warning_minutes"] or 0)
    if not 0 <= out["expiry_warning_minutes"] <= 240:
        raise ValueError("Alerte : entre 0 et 240 minutes")
    out["support_whatsapp"] = re.sub(r"[^\d+]", "", str(out["support_whatsapp"] or ""))[:20]
    pkg = str(out["android_package"] or "").strip()
    if pkg and not PACKAGE_RE.match(pkg):
        raise ValueError("Nom de paquet Android invalide (ex. ht.monwifi.app)")
    out["android_package"] = pkg
    shas = [s.strip().upper() for s in str(out["android_sha256"] or "").replace("\n", ",").split(",") if s.strip()]
    for s in shas:
        if not SHA_RE.match(s):
            raise ValueError("Empreinte SHA-256 invalide : 32 octets en hexadécimal séparés par « : »")
    out["android_sha256"] = ",".join(shas)
    return out


def asset_links(cfg: dict) -> list:
    """Digital Asset Links : prouve à Android que l'application du Play Store appartient à ce site."""
    if not cfg.get("android_package") or not cfg.get("android_sha256"):
        return []
    return [{"relation": ["delegate_permission/common.handle_all_urls"],
             "target": {"namespace": "android_app", "package_name": cfg["android_package"],
                        "sha256_cert_fingerprints": cfg["android_sha256"].split(",")}}]


def plans_for(db: Session, currency: str) -> list[dict]:
    rows = db.execute(select(Plan).where(Plan.is_active.is_(True), Plan.is_public.is_(True))
                      .order_by(Plan.sort_order, Plan.price_htg)).scalars().all()
    return [{"id": p.id, "name": p.name, "summary": plan_summary(p), "color": p.color,
             "price_htg": float(p.price_htg), "price_usd": float(p.price_usd),
             "price_label": price_label(p, currency),
             "validity_seconds": p.validity_seconds, "data_limit_bytes": p.data_limit_bytes} for p in rows]


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def code_status(v: Voucher, router: Router, password: str = "") -> dict:
    """État d'un code pour le client (temps et données restants, renouvelable)."""
    plan = v.plan
    now = utcnow()
    exp = _aware(v.expires_at)
    used = int(v.bytes_in or 0) + int(v.bytes_out or 0)
    out = {
        "code": v.code, "router_id": v.router_id, "status": v.status.value,
        "plan": {"id": plan.id, "name": plan.name, "summary": plan_summary(plan)} if plan else None,
        "first_login_at": v.first_login_at, "expires_at": exp,
        "seconds_left": max(0, int((exp - now).total_seconds())) if exp else (plan.validity_seconds if plan else None),
        "started": v.first_login_at is not None,
        "bytes_used": used,
        "bytes_left": max(0, plan.data_limit_bytes - used) if plan and plan.data_limit_bytes else None,
        "uptime_left": max(0, plan.uptime_limit_seconds - int(v.uptime_seconds or 0))
        if plan and plan.uptime_limit_seconds else None,
        "renewable": v.status in (VoucherStatus.new, VoucherStatus.active, VoucherStatus.expired),
        "usable": v.status in (VoucherStatus.new, VoucherStatus.active) and v.pushed,
    }
    # lien de connexion automatique : seulement si l'appareil connaît déjà le mot de passe
    if password and password == v.password and out["usable"]:
        out["login_url"] = login_url(router, v.code, v.password)
    return out


def price_of(p: Plan, currency: str) -> Decimal:
    return Decimal(p.price_usd if currency == "USD" else p.price_htg)
