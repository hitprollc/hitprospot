from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select

from app.mikrotik.demo import DemoDriver
from app.models import Plan, Reseller, Role, Router, RouterDriver, Sale, User, Voucher, VoucherStatus, utcnow
from app.security import hash_password
from app.services.sync import sync_router
from app.services.vouchers import generate_batch, sync_plan_to_router


def setup_env(db):
    plan = Plan(code="1j", name="1 jour", validity_seconds=86400, rate_down="3M", rate_up="1M", price_htg=Decimal("75"), price_usd=Decimal("0.6"))
    router = Router(name="demo", driver=RouterDriver.demo)
    reseller = Reseller(name="R", commission_percent=Decimal("10"))
    db.add_all([plan, router, reseller])
    db.commit()
    sync_plan_to_router(db, plan, router)
    return plan, router, reseller


def test_generate_unique_and_pushed(db, admin):
    plan, router, _ = setup_env(db)
    batch, vs, errors = generate_batch(db, plan=plan, router=router, quantity=200, created_by=admin, code_length=4)
    assert not errors and batch.pushed_count == 200
    assert len({v.code for v in vs}) == 200 and all(v.code.isdigit() and len(v.code) == 4 for v in vs)
    st = DemoDriver(db, router.id).st
    assert len(st["users"]) == 200


def test_activation_sale_and_expiry(db, admin):
    plan, router, reseller = setup_env(db)
    _, vs, _ = generate_batch(db, plan=plan, router=router, quantity=3, created_by=admin, reseller=reseller)
    drv = DemoDriver(db, router.id)
    drv._login(vs[0].code, drv.st["users"][vs[0].code])
    drv._save()
    rep = sync_router(db, router)
    assert rep["activated"] == 1
    v = db.get(Voucher, vs[0].id)
    assert v.status == VoucherStatus.active and v.expires_at and v.first_login_at
    assert abs((v.expires_at - v.first_login_at).total_seconds() - 86400) < 5
    sale = db.execute(select(Sale).where(Sale.voucher_id == v.id)).scalar_one()
    assert sale.commission_htg == Decimal("7.50") and sale.channel == "reseller"
    assert db.get(Reseller, reseller.id).balance_htg == Decimal("67.50")
    # une 2e synchro ne crée pas de 2e vente
    sync_router(db, router)
    assert db.execute(select(Sale)).scalars().all().__len__() == 1
    # filet de sécurité : expiration dépassée -> suppression du routeur
    v.expires_at = utcnow() - timedelta(minutes=10)
    db.commit()
    drv = DemoDriver(db, router.id)
    u = drv.st["users"][v.code]
    u.pop("exp_ts", None)  # le scheduler du routeur n'a pas fonctionné
    u["comment"] = u["comment"].split("|xts=")[0] + f"|xts={int((utcnow() - timedelta(minutes=10)).timestamp())}"
    drv._save()
    rep = sync_router(db, router)
    assert rep["removed"] == 1 and db.get(Voucher, v.id).status == VoucherStatus.expired
    assert v.code not in DemoDriver(db, router.id).st["users"]


def test_router_side_expiry_detected(db, admin):
    plan, router, _ = setup_env(db)
    _, vs, _ = generate_batch(db, plan=plan, router=router, quantity=1, created_by=admin)
    drv = DemoDriver(db, router.id)
    drv._login(vs[0].code, drv.st["users"][vs[0].code])
    drv._save()
    sync_router(db, router)
    drv = DemoDriver(db, router.id)
    drv.st["users"].pop(vs[0].code)  # le scheduler du MikroTik a supprimé le code
    drv._save()
    rep = sync_router(db, router)
    assert rep["expired"] == 1 and db.get(Voucher, vs[0].id).status == VoucherStatus.expired


def test_api_and_rbac(client, db):
    r = client.post("/api/plans", json={"code": "2h", "name": "2 heures", "validity_seconds": 7200, "price_htg": 40, "price_usd": 0.3})
    assert r.status_code == 201, r.text
    assert client.post("/api/plans", json={"code": "2h", "name": "x"}).status_code == 409
    assert client.post("/api/plans", json={"code": "x", "name": "x", "rate_down": "fast"}).status_code == 422
    rid = client.post("/api/routers", json={"name": "demo", "driver": "demo"}).json()["id"]
    res = client.post("/api/resellers", json={"name": "Boutik"}).json()
    pid = r.json()["plan"]["id"]
    b = client.post("/api/vouchers/batches", json={"plan_id": pid, "router_id": rid, "quantity": 5, "reseller_id": res["id"]})
    assert b.status_code == 201 and b.json()["batch"]["pushed_count"] == 5
    client.post("/api/vouchers/batches", json={"plan_id": pid, "router_id": rid, "quantity": 3})
    assert client.get("/api/vouchers").json()["total"] == 8
    # revendeur : ne voit que ses codes, aucun accès admin
    db.add(User(email="rev@test.ht", password_hash=hash_password("secret123"), role=Role.reseller, reseller_id=res["id"]))
    db.commit()
    from fastapi.testclient import TestClient
    from app.main import app
    c2 = TestClient(app)
    tok = c2.post("/api/auth/login", json={"email": "rev@test.ht", "password": "secret123"}).json()["access_token"]
    c2.headers["Authorization"] = f"Bearer {tok}"
    assert c2.get("/api/vouchers").json()["total"] == 5
    assert c2.get("/api/routers").status_code == 403
    assert c2.post("/api/vouchers/batches", json={"plan_id": pid, "router_id": rid, "quantity": 1}).status_code == 403
    assert client.get("/api/dashboard").status_code == 200
    assert client.get("/api/sessions").status_code == 200


def test_login_bruteforce_limited(client):
    from app.services.ratelimit import login_limiter
    login_limiter.hits.clear()
    codes = [client.post("/api/auth/login", json={"email": "admin@test.ht", "password": "bad"}).status_code for _ in range(10)]
    assert codes[0] == 401 and codes[-1] == 429
    login_limiter.hits.clear()


def test_portal_and_demo_payment(client, db):
    pid = client.post("/api/plans", json={"code": "1h", "name": "1h", "validity_seconds": 3600, "price_htg": 25}).json()["plan"]["id"]
    rid = client.post("/api/routers", json={"name": "demo", "driver": "demo"}).json()["id"]
    html = client.get(f"/portal/{rid}/login.html").text
    assert "$(link-login-only)" in html and "hpsMd5" in html and "$(chap-challenge)" in html
    assert "$(" not in client.get(f"/portal/{rid}/preview/login.html").text
    client.put("/api/settings/portal", json={"online_payment": True})
    r = client.post(f"/buy/{rid}", data={"plan_id": pid, "provider": "demo"}, follow_redirects=False)
    assert r.status_code == 303
    order = r.headers["location"].split("order=")[1]
    for _ in range(2):  # idempotent
        client.get(f"/api/public/payments/demo/return?order={order}&result=success", follow_redirects=False)
    sales = client.get("/api/sales?channel=demo").json()
    assert sales["total"] == 1 and sales["sum_htg"] == 25


def test_demo_provider_disabled_in_production(db, monkeypatch):
    from app.config import get_settings
    from app.payments.registry import enabled_providers
    monkeypatch.setattr(get_settings(), "demo_mode", False)
    assert "demo" not in enabled_providers(db)
