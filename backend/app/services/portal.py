"""Rendu des pages du portail captif (servies au MikroTik via /tool fetch) et des pages d'achat."""
from __future__ import annotations

import os
import re
from decimal import Decimal

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Plan, Router
from . import integrations
from .settings_store import get_setting

TEMPLATES = os.path.join(os.path.dirname(os.path.dirname(__file__)), "templates")
env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html"]))
MIKROTIK_PAGES = {"login.html", "alogin.html", "status.html", "logout.html", "error.html"}


def human_duration(seconds: int) -> str:
    if not seconds:
        return "∞"
    if seconds % 86400 == 0:
        d = seconds // 86400
        return f"{d // 7} sem" if d % 7 == 0 and d >= 7 else f"{d} j"
    if seconds % 3600 == 0:
        return f"{seconds // 3600} h"
    return f"{seconds // 60} min"


def human_bytes(n: int) -> str:
    if not n:
        return ""
    for unit in ("o", "Ko", "Mo", "Go", "To"):
        if n < 1024 or unit == "To":
            return f"{n:.0f} {unit}" if unit in ("o", "Ko") else f"{n:.1f} {unit}".replace(".0 ", " ")
        n /= 1024
    return ""


def human_rate(rate: str) -> str:
    m = re.match(r"^(\d+(?:\.\d+)?)([kMG]?)$", rate)
    if not m:
        return rate
    return f"{m.group(1)} {({'k': 'kbps', 'M': 'Mbps', 'G': 'Gbps', '': 'bps'})[m.group(2)]}"


def plan_summary(p: Plan) -> str:
    parts = [human_duration(p.validity_seconds), human_rate(p.rate_down)]
    if p.data_limit_bytes:
        parts.append(human_bytes(p.data_limit_bytes))
    if p.shared_users > 1:
        parts.append(f"{p.shared_users} appareils")
    return " · ".join(parts)


def price_label(p: Plan, currency: str) -> str:
    htg = f"{Decimal(p.price_htg):,.0f} HTG".replace(",", " ")
    usd = f"${Decimal(p.price_usd):,.2f}"
    return usd if currency == "USD" else htg


def context(db: Session, router: Router) -> dict:
    portal = {**get_setting(db, "portal"), **(router.portal or {})}
    currency = get_setting(db, "currency")["default"]
    plans = db.execute(
        select(Plan).where(Plan.is_active.is_(True), Plan.is_public.is_(True)).order_by(Plan.sort_order, Plan.price_htg)
    ).scalars().all()
    base = integrations.public_url(db)
    return {
        "portal": portal,
        "router_label": router.site.name if router.site else "",
        "plans": [{"id": p.id, "name": p.name, "color": p.color, "summary": plan_summary(p), "price_label": price_label(p, currency),
                   "price_alt": price_label(p, "HTG" if currency == "USD" else "USD") if Decimal(p.price_usd) > 0 else ""} for p in plans],
        "buy_url": f"{base}/buy/{router.id}",
        "app_url": f"{base}/app/?r={router.id}" if get_setting(db, "client_app").get("enabled") else "",
        # itinérance : la page demande au VPS de transférer un code d'un autre site avant la connexion
        "roam_url": f"{base}/api/public/roam" if get_setting(db, "roaming").get("enabled") else "",
        "numeric_codes": get_setting(db, "voucher").get("default_charset") == "digits",
        "router_id": router.id,
    }


def render_page(db: Session, router: Router, page: str, **extra) -> str:
    return env.get_template(f"portal/{page}").render(**context(db, router), **extra)


def login_url(router: Router, code: str, password: str) -> str:
    return f"http://{router.hotspot_dns_name}/login?username={code}&password={password}"


PREVIEW_VARS = {
    "$(link-login-only)": "#", "$(link-orig)": "#", "$(link-login)": "#", "$(link-logout)": "#", "$(link-status)": "#",
    "$(link-redirect)": "#", "$(username)": "123456", "$(ip)": "10.10.0.25", "$(uptime)": "1h12m", "$(bytes-in-nice)": "42 MiB",
    "$(bytes-out-nice)": "512 MiB", "$(session-time-left)": "22h48m", "$(remain-bytes-total-nice)": "", "$(error)": "",
    "$(refresh-timeout-secs)": "60",
}


def preview(html: str) -> str:
    """Remplace les variables MikroTik pour prévisualiser une page dans le navigateur."""
    html = re.sub(r"\$\(if chap-id\).*?\$\(endif\)", "", html, flags=re.S)
    html = re.sub(r"\$\(if error\).*?\$\(endif\)", "", html, flags=re.S)
    html = re.sub(r"\$\(if [^)]*\)(.*?)\$\(endif\)", r"\1", html, flags=re.S)
    for k, v in PREVIEW_VARS.items():
        html = html.replace(k, v)
    return html
