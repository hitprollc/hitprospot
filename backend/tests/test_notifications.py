"""Module 4 : notifications WhatsApp Business Cloud API (requêtes vérifiées, aucun envoi réel)."""
import json
from datetime import timedelta

import httpx
from sqlalchemy import select

from app.models import Notification, Router, RouterDriver, utcnow
from app.services import integrations
from app.services.notify import check_alerts, notify, payload
from app.services.settings_store import get_setting, set_setting


def setup_wa(db, mode="template", daily=False):
    integrations.update(db, "whatsapp", {"phone_number_id": "1234567890", "access_token": "EAAG-secret-token",
                                         "recipients": "+509 3700-0000, 50937111111", "mode": mode,
                                         "template": "hitprospot_alerte", "template_lang": "fr"})
    db.commit()
    set_setting(db, "notifications", {**get_setting(db, "notifications"), "enabled": True, "daily_report": daily,
                                         "daily_report_hour": 21})


class Meta:
    def __init__(self, status=200):
        self.calls, self.status = [], status

    def client(self):
        def h(req: httpx.Request):
            self.calls.append((str(req.url), req.headers["authorization"], json.loads(req.content)))
            if self.status != 200:
                return httpx.Response(self.status, json={"error": {"message": "Invalid parameter", "code": 100}})
            return httpx.Response(200, json={"messaging_product": "whatsapp", "messages": [{"id": "wamid.X"}]})
        return httpx.Client(transport=httpx.MockTransport(h))


def test_template_payload_and_request(db):
    setup_wa(db)
    meta = Meta()
    res = notify(db, "test", "Ligne 1\nLigne 2\t  fin", client=meta.client())
    assert [n.status for n in res] == ["sent", "sent"] and res[0].provider_id == "wamid.X"
    url, auth, body = meta.calls[0]
    assert url == "https://graph.facebook.com/v25.0/1234567890/messages" and auth == "Bearer EAAG-secret-token"
    assert body["to"] == "50937000000" and body["type"] == "template"
    assert body["template"]["name"] == "hitprospot_alerte" and body["template"]["language"]["code"] == "fr"
    # Meta refuse les retours à la ligne dans un paramètre de modèle
    assert body["template"]["components"][0]["parameters"][0]["text"] == "Ligne 1 Ligne 2 fin"
    assert payload({"mode": "text"}, "509", "a\nb")["text"]["body"] == "a\nb"


def test_errors_are_logged_not_raised(db):
    setup_wa(db)
    res = notify(db, "test", "x", client=Meta(status=400).client())
    assert res[0].status == "failed" and "Invalid parameter" in res[0].error and "100" in res[0].error


def test_unconfigured_is_skipped(db):
    set_setting(db, "notifications", {**get_setting(db, "notifications"), "enabled": True})
    res = notify(db, "test", "x")
    assert res[0].status == "skipped"


def test_router_down_then_up_once(db):
    setup_wa(db)
    now = utcnow()
    r = Router(name="Pétion-Ville", driver=RouterDriver.demo, online=False, last_seen_at=now - timedelta(minutes=2),
               last_error="connexion impossible")
    db.add(r)
    db.commit()
    meta = Meta()
    assert check_alerts(db, now=now, client=meta.client()) == 0  # < 5 min : pas encore
    r.last_seen_at = now - timedelta(minutes=6)
    db.commit()
    assert check_alerts(db, now=now, client=meta.client()) == 2  # 2 destinataires
    assert check_alerts(db, now=now, client=meta.client()) == 0  # une seule alerte
    r.online = True
    db.commit()
    assert check_alerts(db, now=now + timedelta(minutes=30), client=meta.client()) == 2
    kinds = [n.kind for n in db.execute(select(Notification).order_by(Notification.id)).scalars()]
    assert kinds == ["router_down", "router_down", "router_up", "router_up"]
    assert "Pétion-Ville" in meta.calls[0][2]["template"]["components"][0]["parameters"][0]["text"]


def test_saturation_cooldown_and_daily_report(db):
    setup_wa(db)
    r = Router(name="R1", driver=RouterDriver.demo, online=True, last_seen_at=utcnow(),
               stats={"cpu_load": 97, "active_count": 10})
    db.add(r)
    db.commit()
    meta = Meta()
    now = utcnow()
    assert check_alerts(db, now=now, client=meta.client()) == 2
    assert check_alerts(db, now=now + timedelta(minutes=10), client=meta.client()) == 0  # délai de répétition
    assert check_alerts(db, now=now + timedelta(minutes=61), client=meta.client()) == 2
    r.stats = {"cpu_load": 10}
    set_setting(db, "notifications", {**get_setting(db, "notifications"), "daily_report": True, "daily_report_hour": 0})
    assert check_alerts(db, now=now, client=meta.client()) == 2  # rapport journalier
    assert check_alerts(db, now=now + timedelta(minutes=5), client=meta.client()) == 0  # une fois par jour
    report = meta.calls[-1][2]["template"]["components"][0]["parameters"][0]["text"]
    assert "rapport du" in report and "routeurs en ligne 1/1" in report


def test_test_endpoint_requires_config(client, db):
    r = client.post("/api/integrations/whatsapp/test").json()
    assert r["ok"] is False
    token_view = client.get("/api/integrations").json()["whatsapp"]["access_token"]
    assert "value" not in token_view  # secret jamais renvoyé
