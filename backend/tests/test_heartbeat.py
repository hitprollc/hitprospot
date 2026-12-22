"""Surveillance externe : heartbeat du worker et /api/health/full."""
from datetime import datetime, timedelta, timezone

import httpx
from fastapi.testclient import TestClient

from app.main import app
from app.services import heartbeat, integrations
from app.services.settings_store import set_setting


class Hook:
    def __init__(self, status=200):
        self.urls, self.status = [], status

    def client(self):
        def h(req):
            self.urls.append(str(req.url))
            return httpx.Response(self.status, text="OK")
        return httpx.Client(transport=httpx.MockTransport(h))


def test_beat_pings_only_when_cycle_ok(db, monkeypatch):
    integrations.update(db, "monitoring", {"heartbeat_url": "https://hc-ping.com/1234-abcd"})
    view = integrations.public_view(db)["monitoring"]["heartbeat_url"]
    assert view["is_set"] and "1234" not in str(view.get("value", ""))  # l'URL (jeton) n'est jamais renvoyée
    monkeypatch.setattr(heartbeat, "_last_ping", 0.0)
    hook = Hook()
    heartbeat.beat(db, False, "routeur", client=hook.client())
    assert hook.urls == []  # cycle en erreur : pas de signe de vie, le service externe alertera
    heartbeat.beat(db, True, client=hook.client())
    heartbeat.beat(db, True, client=hook.client())  # limité à un appel par minute
    assert hook.urls == ["https://hc-ping.com/1234-abcd"]
    ok, msg = heartbeat.ping(db, Hook(404).client(), force=True)
    assert not ok and "404" in msg


def test_health_full(db):
    pub = TestClient(app)
    r = pub.get("/api/health/full")
    assert r.status_code == 503 and r.json()["worker"] == "never"
    heartbeat.record(db, True)
    r = pub.get("/api/health/full")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    old = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    set_setting(db, heartbeat.KEY, {"at": old, "ok": True, "last_ok": old})
    assert pub.get("/api/health/full").json()["worker"] == "stale"
    # un cycle en erreur ne rafraîchit pas « last_ok »
    heartbeat.record(db, False, "boom")
    assert pub.get("/api/health/full").status_code == 503
