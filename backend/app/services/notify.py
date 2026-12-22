"""Notifications WhatsApp via l'API officielle WhatsApp Business Cloud (Meta).

Envoi : POST https://graph.facebook.com/<version>/<phone_number_id>/messages (jeton Bearer).
- mode « template » (recommandé) : modèle de message approuvé dans le WhatsApp Manager, dont le
  corps contient UN paramètre {{1}} (ex. « HitProSpot : {{1}} »). C'est le seul moyen d'écrire à
  un numéro qui n'a pas écrit à l'entreprise dans les dernières 24 h ;
- mode « text » : message libre, accepté par Meta uniquement pendant les 24 h qui suivent un
  message du destinataire (fenêtre de service client).
Aucune notification n'est simulée : sans configuration, rien n'est envoyé (statut « skipped »).

Alertes calculées par le worker (check_alerts) :
- routeur injoignable depuis N minutes, puis rétabli (avec la durée de coupure) ;
- saturation : CPU du routeur ou nombre de clients au-delà du seuil (délai de répétition) ;
- rapport journalier (ventes, recettes, codes actifs, routeurs) à l'heure choisie.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Notification, Router, Sale, Voucher, VoucherStatus, utcnow
from . import integrations
from .settings_store import get_setting

log = logging.getLogger("hitprospot.notify")
TZ = ZoneInfo("America/Port-au-Prince")
GRAPH = "https://graph.facebook.com"


class NotifyError(Exception):
    pass


def recipients(cfg: dict) -> list[str]:
    out = []
    for raw in re.split(r"[,;\n]+", cfg.get("recipients") or ""):
        digits = re.sub(r"\D", "", raw)
        if 8 <= len(digits) <= 15:
            out.append(digits)
    return out


def configured(cfg: dict) -> bool:
    if not (cfg.get("phone_number_id") and cfg.get("access_token") and recipients(cfg)):
        return False
    return cfg.get("mode") == "text" or bool(cfg.get("template"))


def _one_line(text: str) -> str:
    # Meta refuse les retours à la ligne, tabulations et plus de 4 espaces dans un paramètre de modèle
    return re.sub(r"\s+", " ", text).strip()[:1000]


def payload(cfg: dict, to: str, text: str) -> dict:
    if cfg.get("mode") == "text":
        return {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "text",
                "text": {"preview_url": False, "body": text[:4096]}}
    return {
        "messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "template",
        "template": {
            "name": cfg["template"], "language": {"code": cfg.get("template_lang") or "fr"},
            "components": [{"type": "body", "parameters": [{"type": "text", "text": _one_line(text)}]}],
        },
    }


def send_whatsapp(cfg: dict, to: str, text: str, client: httpx.Client | None = None) -> str:
    """Envoie un message ; retourne l'identifiant Meta du message. Lève NotifyError."""
    version = re.sub(r"[^v0-9.]", "", cfg.get("api_version") or "v25.0") or "v25.0"
    pid = re.sub(r"\D", "", str(cfg.get("phone_number_id") or ""))
    url = f"{GRAPH}/{version}/{pid}/messages"
    c = client or httpx.Client(timeout=15)
    try:
        r = c.post(url, json=payload(cfg, to, text), headers={"Authorization": f"Bearer {cfg['access_token']}"})
    except httpx.HTTPError as e:
        raise NotifyError(f"WhatsApp injoignable : {e}") from e
    finally:
        if client is None:
            c.close()
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 400:
        err = data.get("error", {}) if isinstance(data, dict) else {}
        raise NotifyError(f"WhatsApp {r.status_code} : {err.get('message') or r.text[:200]}"
                          + (f" (code {err['code']})" if err.get("code") else ""))
    try:
        return str(data["messages"][0]["id"])
    except (KeyError, IndexError, TypeError):
        return ""


def notify(db: Session, kind: str, text: str, router: Router | None = None, dedup_key: str = "",
           client: httpx.Client | None = None) -> list[Notification]:
    """Envoie à tous les destinataires et journalise chaque envoi (commit inclus)."""
    cfg = integrations.get(db, "whatsapp")
    out = []
    if not configured(cfg):
        n = Notification(kind=kind, router_id=router.id if router else None, message=text, status="skipped",
                         error="WhatsApp non configuré", dedup_key=dedup_key)
        db.add(n)
        db.commit()
        return [n]
    for to in recipients(cfg):
        n = Notification(kind=kind, router_id=router.id if router else None, recipient=to, message=text,
                         dedup_key=dedup_key)
        try:
            n.provider_id = send_whatsapp(cfg, to, text, client)
        except NotifyError as e:
            n.status, n.error = "failed", str(e)[:500]
            log.warning("notification %s vers %s : %s", kind, to, e)
        db.add(n)
        out.append(n)
    db.commit()
    return out


# --- Envoi du code au client (après paiement en ligne, ou par le vendeur) -------------------
def customer_phone(raw: str) -> str:
    """Numéro WhatsApp du client (format international, chiffres). 8 chiffres = numéro haïtien (+509)."""
    if "@" in (raw or ""):
        return ""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 8:
        digits = "509" + digits
    return digits if 10 <= len(digits) <= 15 else ""


def sender_configured(cfg: dict) -> bool:
    """Numéro d'envoi prêt (les destinataires des alertes ne sont pas nécessaires ici)."""
    return bool(cfg.get("phone_number_id") and cfg.get("access_token")) and (
        cfg.get("mode") == "text" or bool(cfg.get("template")))


def code_message(code: str, plan_name: str, renewed: bool = False, expires: str = "") -> str:
    if renewed:
        return f"Votre code Wi-Fi {code} est renouvelé ({plan_name}){' jusqu au ' + expires if expires else ''}. Mèsi !"
    return f"Votre code Wi-Fi : {code} ({plan_name}). Connectez-vous au Wi-Fi puis saisissez ce code. Mèsi !"


def send_customer_code(db: Session, phone: str, voucher: Voucher, plan_name: str, *, renewed: bool = False,
                       dedup_key: str = "", force: bool = False, client: httpx.Client | None = None) -> Notification | None:
    """Envoie le code au client. Sans réglage activé ni numéro valide, n'envoie rien (None).

    force=True : envoi demandé explicitement par un vendeur (ignore le réglage automatique)."""
    if not force and not get_setting(db, "notifications").get("customer_codes"):
        return None
    to = customer_phone(phone)
    if not to:
        return None
    if dedup_key and db.execute(select(Notification.id).where(Notification.dedup_key == dedup_key,
                                                             Notification.status == "sent")).first():
        return None  # déjà envoyé (paiement confirmé deux fois)
    cfg = integrations.get(db, "whatsapp")
    exp = voucher.expires_at.astimezone(TZ).strftime("%d/%m %H:%M") if renewed and voucher.expires_at else ""
    text = code_message(voucher.code, plan_name, renewed, exp)
    n = Notification(kind="customer_renewal" if renewed else "customer_code", router_id=voucher.router_id,
                     recipient=to, message=text.replace(voucher.code, "•" * len(voucher.code)), dedup_key=dedup_key)
    if not sender_configured(cfg):
        n.status, n.error = "skipped", "WhatsApp non configuré"
    else:
        try:
            n.provider_id = send_whatsapp(cfg, to, text, client)
        except NotifyError as e:
            n.status, n.error = "failed", str(e)[:500]
            log.warning("envoi du code au client : %s", e)
    db.add(n)
    db.commit()
    return n


# --- Alertes calculées par le worker --------------------------------------------------------
def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _last(db: Session, kinds: list[str], router_id: int | None = None) -> Notification | None:
    q = select(Notification).where(Notification.kind.in_(kinds))
    if router_id is not None:
        q = q.where(Notification.router_id == router_id)
    return db.execute(q.order_by(Notification.id.desc()).limit(1)).scalar_one_or_none()


def _fmt_duration(delta: timedelta) -> str:
    m = int(delta.total_seconds() // 60)
    return f"{m // 60} h {m % 60:02d} min" if m >= 60 else f"{m} min"


def daily_report_text(db: Session, day: datetime) -> str:
    start = day.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    count, htg, usd = db.execute(select(func.count(), func.coalesce(func.sum(Sale.amount_htg), 0),
                                        func.coalesce(func.sum(Sale.amount_usd), 0))
                                 .where(Sale.created_at >= start.astimezone(timezone.utc),
                                        Sale.created_at < end.astimezone(timezone.utc))).one()
    active = db.execute(select(func.count()).select_from(Voucher).where(Voucher.status == VoucherStatus.active)).scalar()
    routers = db.execute(select(Router).where(Router.is_enabled.is_(True))).scalars().all()
    online = sum(1 for r in routers if r.online)
    clients = sum((r.stats or {}).get("active_count", 0) for r in routers if r.online)
    company = get_setting(db, "company").get("name") or "HitProSpot"
    down = ", ".join(r.name for r in routers if not r.online)
    def n(x, d=0):
        return f"{float(x):,.{d}f}".replace(",", " ")

    return (f"{company} · rapport du {start:%d/%m/%Y} : {count} vente(s), {n(htg)} HTG"
            + (f" + {n(usd, 2)} USD" if usd else "")
            + f" · {active} code(s) actif(s) · {clients} client(s) connecté(s) · routeurs en ligne {online}/{len(routers)}"
            + (f" (hors ligne : {down})" if down else ""))


def check_alerts(db: Session, now: datetime | None = None, client: httpx.Client | None = None) -> int:
    """Calcule et envoie les alertes dues. Retourne le nombre de notifications créées."""
    cfg = get_setting(db, "notifications")
    if not cfg.get("enabled"):
        return 0
    now = now or utcnow()
    sent = 0
    for r in db.execute(select(Router).where(Router.is_enabled.is_(True))).scalars().all():
        last = _last(db, ["router_down", "router_up"], r.id)
        is_down_notified = last is not None and last.kind == "router_down"
        seen = _aware(r.last_seen_at)
        if not r.online and seen and cfg.get("router_down") and not is_down_notified:
            if now - seen >= timedelta(minutes=int(cfg.get("router_down_minutes", 5))):
                local = seen.astimezone(TZ)
                sent += len(notify(db, "router_down", f"⚠️ Routeur « {r.name} » injoignable depuis {local:%H:%M} "
                                   f"({_fmt_duration(now - seen)}). Erreur : {r.last_error[:120] or 'aucune réponse'}",
                                   r, client=client))
        elif r.online and is_down_notified:
            if cfg.get("router_up"):
                outage = now - _aware(last.created_at) + timedelta(minutes=int(cfg.get("router_down_minutes", 5)))
                sent += len(notify(db, "router_up", f"✅ Routeur « {r.name} » rétabli (coupure d'environ "
                                   f"{_fmt_duration(outage)}).", r, client=client))
            else:  # on referme l'état « hors ligne » sans envoyer
                db.add(Notification(kind="router_up", router_id=r.id, status="skipped", message="rétabli"))
                db.commit()
        if r.online and cfg.get("saturation"):
            stats = r.stats or {}
            reasons = []
            cpu = stats.get("cpu_load")
            if cpu is not None and int(cfg.get("saturation_cpu") or 0) and float(cpu) >= float(cfg["saturation_cpu"]):
                reasons.append(f"CPU {cpu} %")
            limit = int(cfg.get("saturation_clients") or 0)
            if limit and stats.get("active_count", 0) >= limit:
                reasons.append(f"{stats['active_count']} clients connectés (seuil {limit})")
            for wan in stats.get("wan_saturated", []) or []:  # module de supervision WAN
                reasons.append(f"lien {wan} saturé")
            if reasons:
                prev = _last(db, ["saturation"], r.id)
                cooldown = timedelta(minutes=int(cfg.get("saturation_cooldown_minutes", 60)))
                if not prev or now - _aware(prev.created_at) >= cooldown:
                    sent += len(notify(db, "saturation", f"🔥 Saturation sur « {r.name} » : {', '.join(reasons)}.",
                                       r, client=client))
    if cfg.get("daily_report"):
        local = now.astimezone(TZ)
        key = f"daily:{local:%Y-%m-%d}"
        if local.hour >= int(cfg.get("daily_report_hour", 21)) and not db.execute(
                select(Notification.id).where(Notification.dedup_key == key)).first():
            sent += len(notify(db, "daily_report", daily_report_text(db, local), dedup_key=key, client=client))
    return sent
