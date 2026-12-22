"""Application client (/app) : configuration, état des codes, achat, alertes push, assetlinks."""
from datetime import timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api import client_app as capi
from app.main import app
from app.models import Payment, Plan, PushSubscription, PushTarget, Router, RouterDriver, VoucherStatus, utcnow
from app.payments.base import VerifyResult
from app.services import payments as paysvc
from app.services import webpush
from app.services.settings_store import get_setting, set_setting
from app.services.vouchers import generate_batch, sync_plan_to_router

FCM = "https://fcm.googleapis.com/fcm/send/abc123"


def env(db, admin):
    plan = Plan(code="1j", name="1 jour", price_htg=Decimal("150"), price_usd=Decimal("1.2"), data_limit_bytes=10**9)
    rt = Router(name="Lakay", driver=RouterDriver.demo)
    db.add_all([plan, rt])
    db.commit()
    sync_plan_to_router(db, plan, rt)
    _, vs, _ = generate_batch(db, plan=plan, router=rt, quantity=1, created_by=admin)
    for lim in (capi.lookup_fail_ip, capi.lookup_fail_router, capi.push_limiter):
        lim.hits.clear()
    return plan, rt, vs[0]


def test_config_and_status(db, admin):
    plan, rt, v = env(db, admin)
    pub = TestClient(app)
    c = pub.get("/api/public/app/config", params={"r": rt.id}).json()
    assert c["router"]["name"] == "Lakay" and c["plans"][0]["name"] == "1 jour"
    assert c["push_public_key"] and len(c["push_public_key"]) > 80
    assert c["push_public_key"] == pub.get("/api/public/app/config").json()["push_public_key"]  # clés stables
    r = pub.post("/api/public/app/codes/status", json={"codes": [{"router_id": rt.id, "code": v.code},
                                                                 {"router_id": rt.id, "code": "nope99"}]}).json()
    assert r[0]["status"] == "new" and r[0]["bytes_left"] == 10**9 and r[0]["login_url"].endswith(f"password={v.password}")
    assert r[1]["status"] == "unknown"
    # pas de lien de connexion sans le bon mot de passe
    v.password = "autre1"
    db.commit()
    r = pub.post("/api/public/app/codes/status", json={"codes": [{"router_id": rt.id, "code": v.code}]}).json()
    assert "login_url" not in r[0]


def test_unknown_codes_are_rate_limited(db, admin):
    plan, rt, v = env(db, admin)
    pub = TestClient(app)
    for i in range(2):
        pub.post("/api/public/app/codes/status", json={"codes": [{"router_id": rt.id, "code": f"x{i}{j}xx"} for j in range(10)]})
    assert pub.post("/api/public/app/codes/status", json={"codes": [{"router_id": rt.id, "code": v.code}]}).status_code == 429


def test_buy_through_app_then_fetch_code(db, admin):
    plan, rt, v = env(db, admin)
    pub = TestClient(app)
    r = pub.post("/api/public/app/buy", json={"router_id": rt.id, "plan_id": plan.id, "provider": "demo", "phone": "37001234"})
    assert r.status_code == 200, r.text
    o = r.json()
    assert o["redirect_url"] and o["token"]
    assert pub.get(f"/api/public/app/orders/{o['order_id']}", params={"t": "bad"}).status_code == 404
    assert pub.get(f"/api/public/app/orders/{o['order_id']}", params={"t": o["token"]}).json()["status"] == "pending"
    p = db.execute(select(Payment)).scalar_one()
    paysvc.fulfill(db, p, VerifyResult(paid=True, provider_reference="TX-APP"))
    res = pub.get(f"/api/public/app/orders/{o['order_id']}", params={"t": o["token"]}).json()
    assert res["status"] == "paid" and res["code"] and res["login_url"].startswith("http://")
    bad = pub.post("/api/public/app/buy", json={"router_id": rt.id, "plan_id": plan.id, "provider": "demo", "renew_code": "zzz999"})
    assert bad.status_code == 400 and "introuvable" in bad.json()["detail"]


def test_push_subscribe_and_expiry_alert(db, admin):
    plan, rt, v = env(db, admin)
    pub = TestClient(app)
    sub = {"endpoint": FCM, "keys": {"p256dh": "BPk" + "a" * 84, "auth": "x" * 22}}
    bad = {**sub, "endpoint": "https://evil.example.com/push"}
    assert pub.post("/api/public/app/push", json={"subscription": bad, "codes": []}).status_code == 422
    assert pub.post("/api/public/app/push", json={"subscription": sub, "lang": "ht",
                                                  "codes": [{"router_id": rt.id, "code": v.code}]}).status_code == 200
    assert db.execute(select(PushTarget)).scalar_one().voucher_id == v.id
    v.status, v.expires_at = VoucherStatus.active, utcnow() + timedelta(minutes=10)
    db.commit()
    sent = []
    fake = lambda **kw: sent.append(kw)  # noqa: E731
    assert webpush.check_expiring(db, sender=fake) == 1
    assert webpush.check_expiring(db, sender=fake) == 1 - 1  # une seule alerte par échéance
    assert "fini nan" in sent[0]["data"] and sent[0]["subscription_info"]["endpoint"] == FCM
    v.expires_at = utcnow() + timedelta(minutes=5)  # renouvelé puis de nouveau proche : nouvelle alerte
    db.commit()
    assert webpush.check_expiring(db, sender=fake) == 1
    # le téléphone retire le code : plus de cible
    pub.post("/api/public/app/push", json={"subscription": sub, "codes": []})
    assert db.execute(select(PushTarget)).first() is None
    pub.post("/api/public/app/push/unsubscribe", json={"endpoint": FCM})
    assert db.execute(select(PushSubscription)).first() is None


def test_expired_subscription_is_removed(db, admin):
    from pywebpush import WebPushException

    class R:
        status_code = 410

    plan, rt, v = env(db, admin)
    s = PushSubscription(endpoint=FCM, p256dh="k", auth="a")
    db.add(s)
    db.commit()

    def gone(**kw):
        raise WebPushException("gone", response=R())
    assert webpush.send(db, s, {"title": "x"}, sender=gone) is False
    db.commit()
    assert db.execute(select(PushSubscription)).first() is None


def test_assetlinks_and_settings_validation(client, db):
    assert TestClient(app).get("/.well-known/assetlinks.json").json() == []
    sha = ":".join(["AB"] * 32)
    assert client.put("/api/settings/client_app", json={**get_setting(db, "client_app"), "android_package": "bad"}).status_code == 422
    assert client.put("/api/settings/client_app", json={**get_setting(db, "client_app"), "android_sha256": "12:34"}).status_code == 422
    r = client.put("/api/settings/client_app", json={**get_setting(db, "client_app"), "android_package": "ht.lakay.wifi",
                                                     "android_sha256": sha.lower()})
    assert r.status_code == 200
    links = TestClient(app).get("/.well-known/assetlinks.json").json()
    assert links[0]["target"]["package_name"] == "ht.lakay.wifi" and links[0]["target"]["sha256_cert_fingerprints"] == [sha]
    set_setting(db, "client_app", {**get_setting(db, "client_app"), "enabled": False})
    assert TestClient(app).get("/api/public/app/config").status_code == 404


def test_real_encryption_and_vapid(db, monkeypatch):
    """Chiffrement RFC 8291 et en-tête VAPID réels (seul l'envoi HTTP est intercepté)."""
    import base64

    import requests
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    p256 = base64.urlsafe_b64encode(key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)).decode().rstrip("=")
    auth = base64.urlsafe_b64encode(b"0123456789abcdef").decode().rstrip("=")
    s = PushSubscription(endpoint=FCM, p256dh=p256, auth=auth)
    db.add(s)
    db.commit()
    seen = {}

    def fake_post(self, url, data=None, headers=None, timeout=None, **kw):
        seen.update(url=url, headers=headers, body=data)
        r = requests.Response()
        r.status_code = 201
        return r
    monkeypatch.setattr(requests.Session, "post", fake_post)
    monkeypatch.setattr(requests, "post", lambda *a, **k: fake_post(None, *a, **k))
    assert webpush.send(db, s, {"title": "Test"}) is True
    assert seen["url"] == FCM and seen["headers"]["content-encoding"] == "aes128gcm"
    assert seen["headers"]["authorization"].startswith("vapid t=") and len(seen["body"]) > 50


def test_result_page_links_back_to_app(db, admin):
    plan, rt, v = env(db, admin)
    pub = TestClient(app)
    o = pub.post("/api/public/app/buy", json={"router_id": rt.id, "plan_id": plan.id, "provider": "demo"}).json()
    paysvc.fulfill(db, db.execute(select(Payment)).scalar_one(), VerifyResult(paid=True, provider_reference="TX-R"))
    html = pub.get(f"/buy/result/{o['order_id']}", params={"t": o["token"]}).text
    assert f"/app/?r={rt.id}&amp;order={o['order_id']}&amp;t={o['token']}" in html
    assert f"/app/?r={rt.id}" in pub.get(f"/portal/{rt.id}/login.html").text


def test_privacy_page(db):
    pub = TestClient(app)
    r = pub.get("/privacy")
    assert r.status_code == 200 and "Kreyòl" in r.text and "MonCash" in r.text
