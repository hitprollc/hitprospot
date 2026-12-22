"""Surveillance externe du serveur HitProSpot.

Le serveur ne peut pas signaler sa propre panne (coupure de courant, VPS arrêté, Internet coupé) :
c'est un service extérieur qui alerte quand il ne reçoit plus de nouvelles. Deux méthodes :

1. heartbeat (« dead man's switch ») : le worker appelle une URL à chaque cycle réussi ;
   Healthchecks.io, Uptime Kuma (moniteur « Push »), Better Stack… alertent si les appels cessent ;
2. /api/health/full : un moniteur HTTP extérieur (UptimeRobot, Uptime Kuma…) interroge cette URL,
   qui répond 503 si la base de données ou le worker ne fonctionnent plus.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import get_settings
from . import integrations
from .settings_store import get_setting, set_setting

log = logging.getLogger("hitprospot.heartbeat")
KEY = "worker_heartbeat"
MIN_PING_SECONDS = 50  # pas plus d'un appel par minute environ
_last_ping = 0.0


def stale_after() -> int:
    return max(3 * get_settings().sync_interval_seconds, 300)


def record(db: Session, ok: bool, error: str = "") -> None:
    now = datetime.now(timezone.utc)
    prev = get_setting(db, KEY) or {}
    value = {"at": now.isoformat(), "ok": ok, "error": error[:300],
             "last_ok": now.isoformat() if ok else prev.get("last_ok", "")}
    set_setting(db, KEY, value)


def ping(db: Session, client: httpx.Client | None = None, force: bool = False) -> tuple[bool, str]:
    """Appelle l'URL heartbeat configurée. Ne lève jamais d'exception."""
    global _last_ping
    url = integrations.get(db, "monitoring").get("heartbeat_url") or ""
    if not url:
        return False, "URL heartbeat non configurée"
    if not force and time.monotonic() - _last_ping < MIN_PING_SECONDS:
        return True, "déjà envoyé"
    c = client or httpx.Client(timeout=10, follow_redirects=True)
    try:
        r = c.get(url, headers={"User-Agent": "HitProSpot-heartbeat"})
        if r.status_code >= 400:
            return False, f"HTTP {r.status_code} : {r.text[:120]}"
        _last_ping = time.monotonic()
        return True, f"HTTP {r.status_code}"
    except httpx.HTTPError as e:
        return False, f"injoignable : {e}"[:200]
    finally:
        if client is None:
            c.close()


def beat(db: Session, ok: bool, error: str = "", client: httpx.Client | None = None) -> None:
    """Fin de cycle du worker : enregistre l'état et prévient le service externe si tout va bien."""
    try:
        record(db, ok, error)
    except Exception:
        db.rollback()
        log.exception("enregistrement du heartbeat")
    if ok:
        sent, msg = ping(db, client)
        if not sent and msg != "URL heartbeat non configurée":
            log.warning("heartbeat externe : %s", msg)


def status(db: Session) -> tuple[int, dict]:
    """État pour /api/health/full : (code HTTP, détail sans information sensible)."""
    out: dict = {"status": "ok", "db": "ok", "worker": "ok"}
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        return 503, {"status": "error", "db": "error", "worker": "unknown"}
    hb = get_setting(db, KEY) or {}
    last = hb.get("last_ok")
    if not last:
        out.update(worker="never", status="error")
        return 503, out
    age = int((datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds())
    out["worker_age_seconds"] = age
    if age > stale_after():
        out.update(worker="stale", status="error")
        return 503, out
    return 200, out
