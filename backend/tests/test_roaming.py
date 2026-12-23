"""Codes utilisables sur tous les sites : transfert avec le temps et les données restants."""
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.api import client_app as capi
from app.api import roaming as rapi
from app.main import app
from app.mikrotik.base import RouterError
from app.mikrotik.demo import DemoDriver
from app.models import AuditLog, Plan, Router, RouterDriver, Voucher, VoucherStatus, utcnow
from app.services import roaming
from app.services.portal import render_page
from app.services.settings_store import set_setting
from app.services.sync import parse_comment, sync_router
from app.services.vouchers import generate_batch, sync_plan_to_router


def env(db, admin, on=True):
    plan = Plan(code="1j", name="1 jour", price_htg=Decimal("150"), validity_seconds=86400, data_limit_bytes=10**9)
    a, b = Router(name="Petionville", driver=RouterDriver.demo), Router(name="Saint-Marc", driver=RouterDriver.demo)
    db.add_all([plan, a, b])
    db.commit()
    for r in (a, b):
        sync_plan_to_router(db, plan, r)
    _, vs, _ = generate_batch(db, plan=plan, router=a, quantity=2, created_by=admin)
    set_setting(db, "roaming", {"enabled": on})
    for lim in (rapi.fail_ip, rapi.fail_router, capi.lookup_fail_ip, capi.lookup_fail_router):
        lim.hits.clear()
    return plan, a, b, vs


def roam(pub, r, code, lang="ht"):
    return pub.post("/api/public/roam", data={"r": r.id, "username": code, "password": code, "lang": lang})


def users(db, r):
    return DemoDriver(db, r.id).st["users"]


def test_disabled_by_default(db, admin):
    plan, a, b, vs = env(db, admin, on=False)
    pub = TestClient(app)
    res = roam(pub, b, vs[0].code)
    assert res.json()["status"] == "off" and res.headers["access-control-allow-origin"] == "*"
    assert "api/public/roam" not in render_page(db, b, "login.html")
    assert vs[0].code not in users(db, b)


def test_unused_code_moves_to_other_site(db, admin):
    plan, a, b, vs = env(db, admin)
    pub = TestClient(app)
    assert "api/public/roam" in render_page(db, b, "login.html")
    assert roam(pub, a, vs[0].code).json()["status"] == "local"  # code du site : rien à faire
    assert roam(pub, b, vs[0].code).json() == {"status": "moved", "router_id": b.id}
    v = db.get(Voucher, vs[0].id)
    db.refresh(v)
    assert v.router_id == b.id and v.status == VoucherStatus.new and v.roamed_at and not v.stale_router_id
    assert vs[0].code in users(db, b) and vs[0].code not in users(db, a)
    assert users(db, b)[vs[0].code]["limit_bytes"] == 10**9
    assert roam(pub, b, vs[0].code).json()["status"] == "local"
    assert db.query(AuditLog).filter(AuditLog.action == "voucher.roam").count() == 1
    # l'application retrouve le code enregistré avec l'ancien site
    r = pub.post("/api/public/app/codes/status", json={"codes": [{"router_id": a.id, "code": v.code}]}).json()
    assert r[0]["router_id"] == b.id and r[0]["status"] == "new"
    # la synchro de l'ancien site ne touche plus au code, celle du nouveau le garde
    sync_router(db, a)
    sync_router(db, b)
    db.refresh(v)
    assert v.status == VoucherStatus.new and v.pushed and vs[0].code in users(db, b)


def test_app_sees_code_from_other_site(db, admin):
    plan, a, b, vs = env(db, admin)
    pub = TestClient(app)
    ref = {"router_id": b.id, "code": vs[0].code}
    r = pub.post("/api/public/app/codes/status", json={"codes": [ref]}).json()[0]
    assert r["router_id"] == a.id and r["status"] == "new"  # l'application propose « Sèvi ak li isit la »
    set_setting(db, "roaming", {"enabled": False})
    assert pub.post("/api/public/app/codes/status", json={"codes": [ref]}).json()[0]["status"] == "unknown"


def test_active_code_keeps_expiry_and_remaining_data(db, admin):
    plan, a, b, vs = env(db, admin)
    drv = DemoDriver(db, a.id)
    u = drv.st["users"][vs[0].code]
    drv._login(vs[0].code, u)
    u["bytes_out"] = 300 * 10**6
    drv._save()
    sync_router(db, a)
    v = db.get(Voucher, vs[0].id)
    exp = v.expires_at
    assert v.status == VoucherStatus.active and exp
    assert roaming.transfer(db, v, b).router_id == b.id
    nu = users(db, b)[v.code]
    meta = parse_comment(nu["comment"])
    assert int(meta["xts"]) == int(exp.timestamp()) and "first" in meta
    assert v.carried_bytes >= 300 * 10**6 and v.bytes_out == 0
    assert nu["limit_bytes"] == 10**9 - v.carried_bytes
    st = TestClient(app).post("/api/public/app/codes/status", json={"codes": [{"router_id": b.id, "code": v.code}]}).json()[0]
    assert st["bytes_left"] == nu["limit_bytes"] and st["status"] == "active" and st["seconds_left"] > 86000
    sync_router(db, b)
    db.refresh(v)
    assert v.status == VoucherStatus.active and v.expires_at.replace(tzinfo=None) == exp.replace(tzinfo=None)
    assert v.code in users(db, b)
    # le routeur d'arrivée expire lui-même le code à l'échéance (hps-guard / scheduler)
    assert users(db, b)[v.code]["exp_ts"] == int(exp.timestamp())


def test_refusals(db, admin):
    plan, a, b, vs = env(db, admin)
    pub = TestClient(app)
    v = db.get(Voucher, vs[0].id)
    v.status, v.expires_at = VoucherStatus.active, utcnow() + timedelta(seconds=20)
    db.commit()
    r = roam(pub, b, v.code).json()
    assert r["status"] == "refused" and r["message"].startswith("Kòd sa a ekspire")  # moins d'une minute
    v.status = VoucherStatus.expired
    db.commit()
    assert roam(pub, b, v.code).json()["status"] == "unknown"  # seuls les codes neufs / en cours voyagent
    with pytest.raises(roaming.RoamError) as e:
        roaming.transfer(db, v, b)
    assert e.value.key == "expired"
    assert roaming.message("expired", "ht").startswith("Kòd sa a ekspire")
    # mauvais mot de passe : inconnu, compté comme échec
    r = pub.post("/api/public/roam", data={"r": b.id, "username": vs[1].code, "password": "faux"}).json()
    assert r["status"] == "unknown" and rapi.fail_ip.hits


def test_unknown_codes_are_rate_limited(db, admin):
    plan, a, b, vs = env(db, admin)
    pub = TestClient(app)
    for i in range(30):
        roam(pub, b, f"zz{i:04d}")
    assert roam(pub, b, vs[0].code).json()["status"] == "limited"


def test_source_offline_cleaned_later(db, admin, monkeypatch):
    plan, a, b, vs = env(db, admin)
    from app.services import roaming as mod

    real = mod.get_driver

    def flaky(db_, r):
        if r.id == a.id:
            raise RouterError("hors ligne")
        return real(db_, r)

    monkeypatch.setattr(mod, "get_driver", flaky)
    v = roaming.transfer(db, db.get(Voucher, vs[0].id), b)
    assert v.router_id == b.id and v.stale_router_id == a.id and v.code in users(db, b)
    assert v.code in users(db, a)  # encore sur l'ancien site (injoignable)
    monkeypatch.undo()
    sync_router(db, a)  # l'ancien site revient : le code y est supprimé
    db.refresh(v)
    assert v.code not in users(db, a) and v.stale_router_id is None and v.router_id == b.id


def test_target_failure_restores_source(db, admin, monkeypatch):
    plan, a, b, vs = env(db, admin)
    from app.services import roaming as mod

    real = mod.get_driver

    def flaky(db_, r):
        if r.id == b.id:
            raise RouterError("hors ligne")
        return real(db_, r)

    monkeypatch.setattr(mod, "get_driver", flaky)
    r = roam(TestClient(app), b, vs[0].code).json()
    assert r["status"] == "refused" and "Routè" in r["message"]
    v = db.get(Voucher, vs[0].id)
    db.refresh(v)
    assert v.router_id == a.id and users(db, a)[v.code]["disabled"] is False


def test_app_roam_and_renewal_resets_carried(db, admin):
    plan, a, b, vs = env(db, admin)
    pub = TestClient(app)
    assert pub.get("/api/public/app/config").json()["roaming"] is True
    r = pub.post("/api/public/app/codes/roam", json={"router_id": b.id, "code": vs[0].code}).json()
    assert r["status"] == "moved" and r["login_url"].endswith(f"password={vs[0].password}")
    v = db.get(Voucher, vs[0].id)
    db.refresh(v)
    v.carried_bytes = 5
    db.commit()
    from app.services.renewals import apply_now, create_renewal

    drv = DemoDriver(db, b.id)
    drv._login(v.code, drv.st["users"][v.code])
    drv._save()
    sync_router(db, b)
    ren = apply_now(db, create_renewal(db, v, plan, channel="cash", user=admin))
    db.refresh(v)
    assert ren.status == "applied" and v.carried_bytes == 0
