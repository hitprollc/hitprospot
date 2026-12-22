"""Notifications Web Push (standard W3C, chiffrement RFC 8291, authentification VAPID RFC 8292)
pour l'application client : « votre code expire dans 15 min ».

Les clés VAPID sont créées automatiquement au premier usage et gardées dans `settings`
(clé privée chiffrée). Les envois partent du serveur vers le service push du navigateur
(Google, Mozilla, Apple) : le téléphone les reçoit quand il a Internet.
"""
from __future__ import annotations

import base64
import json
import logging
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives import serialization
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import PushSubscription, PushTarget, Setting, Voucher, VoucherStatus, utcnow
from ..security import decrypt_secret, encrypt_secret
from . import integrations
from .settings_store import get_setting

log = logging.getLogger("hitprospot.webpush")
KEY = "webpush_vapid"
MAX_FAILURES = 5

TEXTS = {
    "fr": ("Wi-Fi : bientôt fini", "Votre code {code} expire dans {min} min. Renouvelez-le pour rester connecté."),
    "ht": ("Wi-Fi : prèske fini", "Kòd {code} ou a ap fini nan {min} minit. Renouvle l pou w rete konekte."),
    "en": ("Wi-Fi: ending soon", "Your code {code} expires in {min} min. Renew it to stay connected."),
}


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def keys(db: Session) -> tuple[str, str]:
    """(clé publique base64url pour le navigateur, clé privée PEM). Créées au premier appel."""
    row = db.get(Setting, KEY)
    if row and isinstance(row.value, dict) and row.value.get("private"):
        return row.value["public"], decrypt_secret(row.value["private"])
    from py_vapid import Vapid02

    v = Vapid02()
    v.generate_keys()
    pub = _b64(v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
    pem = v.private_pem().decode()
    if row is None:
        row = Setting(key=KEY, value={})
        db.add(row)
    row.value = {"public": pub, "private": encrypt_secret(pem)}
    db.commit()
    return pub, pem


def _claims_sub(db: Session) -> str:
    """Contact VAPID exigé par les services push (`https://domaine` ou `mailto:`) : le domaine public."""
    from urllib.parse import urlparse

    u = urlparse(integrations.public_url(db) or "")
    if u.scheme == "https" and u.hostname and "." in u.hostname:
        return f"https://{u.hostname}"
    return "https://localhost"  # serveur sans domaine HTTPS : les alertes push n'y sont de toute façon pas utilisables


def send(db: Session, sub: PushSubscription, payload: dict, sender=None) -> bool:
    """Envoie une notification ; supprime l'abonnement si le service le déclare expiré (404/410)."""
    from pywebpush import WebPushException, webpush

    from py_vapid import Vapid02

    _, pem = keys(db)
    sender = sender or webpush
    try:
        sender(subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
               data=json.dumps(payload), vapid_private_key=Vapid02.from_pem(pem.encode()),
               vapid_claims={"sub": _claims_sub(db)}, ttl=900, timeout=10)
        sub.failures, sub.last_sent_at = 0, utcnow()
        return True
    except WebPushException as e:
        code = getattr(getattr(e, "response", None), "status_code", 0)
        if code in (404, 410):
            db.delete(sub)
        else:
            sub.failures += 1
            if sub.failures >= MAX_FAILURES:
                db.delete(sub)
        log.info("web push %s : %s", code, str(e)[:200])
        return False
    except Exception as e:  # réseau
        sub.failures += 1
        log.info("web push : %s", str(e)[:200])
        return False


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def check_expiring(db: Session, sender=None) -> int:
    """Worker : alerte les téléphones dont un code suivi expire bientôt. Renvoie le nombre d'envois."""
    minutes = int(get_setting(db, "client_app").get("expiry_warning_minutes") or 0)
    if minutes <= 0:
        return 0
    now = utcnow()
    rows = db.execute(
        select(PushTarget, Voucher, PushSubscription)
        .join(Voucher, Voucher.id == PushTarget.voucher_id)
        .join(PushSubscription, PushSubscription.id == PushTarget.subscription_id)
        .where(Voucher.status == VoucherStatus.active, Voucher.expires_at.is_not(None),
               Voucher.expires_at > now, Voucher.expires_at <= now + timedelta(minutes=minutes))
    ).all()
    sent = 0
    base = integrations.public_url(db)
    for target, v, sub in rows:
        exp = _aware(v.expires_at)
        if target.notified_for and abs((_aware(target.notified_for) - exp).total_seconds()) < 1:
            continue  # déjà prévenu pour cette échéance
        title, body = TEXTS.get(sub.lang, TEXTS["fr"])
        left = max(1, int((exp - now).total_seconds() // 60))
        ok = send(db, sub, {"title": title, "body": body.format(code=v.code, min=left), "tag": f"exp-{v.id}",
                            "url": f"{base}/app/?r={v.router_id}&renew={v.code}"}, sender)
        if sub in db:  # pas supprimé
            target.notified_for = exp
        sent += int(ok)
    db.commit()
    return sent
