"""Module 2 : renouvellement des forfaits sans changer de code."""
import time
from decimal import Decimal

from sqlalchemy import select

from app.db import SessionLocal
from app.mikrotik.base import RouterError
from app.mikrotik.demo import DemoDriver
from app.models import (Payment, Plan, Renewal, Reseller, Role, Router, RouterDriver, Sale, User, Voucher,
                        VoucherStatus)
from app.payments.base import VerifyResult
from app.security import hash_password
from app.services import payments as paysvc
from app.services import renewals as rensvc
from app.services.sync import sync_router as _sync
from app.services.vouchers import generate_batch, sync_plan_to_router


def env(db, admin):
    h1 = Plan(code="1h", name="1 h", validity_seconds=3600, price_htg=Decimal("50"), price_usd=Decimal("0.5"))
    d1 = Plan(code="1j", name="1 jour", validity_seconds=86400, price_htg=Decimal("150"), price_usd=Decimal("1.2"),
              rate_down="5M")
    rt = Router(name="demo", driver=RouterDriver.demo)
    db.add_all([h1, d1, rt])
    db.commit()
    for p in (h1, d1):
        sync_plan_to_router(db, p, rt)
    _, vs, _ = generate_batch(db, plan=h1, router=rt, quantity=1, created_by=admin)
    return h1, d1, rt, vs[0]


def sync_router(db, rt):
    db.expire_all()  # l'état du routeur simulé a pu être modifié par une autre session (API)
    return _sync(db, db.get(Router, rt.id))


def state(db, rt):
    db.expire_all()
    return DemoDriver(db, rt.id).st


def login(db, rt, code):
    db.expire_all()
    drv = DemoDriver(db, rt.id)
    assert drv._login(code, drv.st["users"][code])
    drv._save()
    return drv


def xts(db, rt, code) -> int:
    import re
    return int(re.search(r"\|xts=(\d+)", state(db, rt)["users"][code]["comment"]).group(1))


def test_active_code_is_extended_and_sale_recorded(client, db, admin):
    h1, d1, rt, v = env(db, admin)
    login(db, rt, v.code)
    sync_router(db, rt)
    before = xts(db, rt, v.code)
    r = client.post(f"/api/renewals/voucher/{v.id}", json={"plan_id": d1.id})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "applied" and body["mode"] == "extended"
    assert xts(db, rt, v.code) == before + 86400  # la durée s'ajoute au temps restant
    u = state(db, rt)["users"][v.code]
    assert u["profile"] == d1.profile_name and not u["disabled"]
    db.expire_all()
    v = db.get(Voucher, v.id)
    assert v.plan_id == d1.id and v.status == VoucherStatus.active and int(v.expires_at.timestamp()) == before + 86400
    sales = db.execute(select(Sale).where(Sale.voucher_id == v.id)).scalars().all()
    assert sorted(float(s.amount_htg) for s in sales) == [50.0, 150.0]
    sync_router(db, rt)  # la synchro ne casse pas le renouvellement
    db.expire_all()
    assert db.get(Voucher, v.id).status == VoucherStatus.active


def test_expired_and_cleaned_code_comes_back(client, db, admin):
    h1, d1, rt, v = env(db, admin)
    drv = login(db, rt, v.code)
    drv._expire(v.code)
    drv._save()
    sync_router(db, rt)  # vente enregistrée puis code nettoyé du routeur
    assert v.code not in state(db, rt)["users"]
    r = client.post(f"/api/renewals/voucher/{v.id}", json={"plan_id": h1.id})
    assert r.json()["mode"] == "repushed"
    db.expire_all()
    v = db.get(Voucher, v.id)
    assert v.status == VoucherStatus.new and v.pushed and not v.first_login_at
    login(db, rt, v.code)  # le client se reconnecte avec le MÊME code
    sync_router(db, rt)
    db.expire_all()
    assert db.get(Voucher, v.id).status == VoucherStatus.active
    assert len(db.execute(select(Sale).where(Sale.voucher_id == v.id)).scalars().all()) == 2  # pas de doublon


def test_expired_code_still_on_router_is_reset(client, db, admin):
    h1, d1, rt, v = env(db, admin)
    drv = login(db, rt, v.code)
    drv._expire(v.code)
    drv._save()
    r = client.post(f"/api/renewals/voucher/{v.id}", json={"plan_id": h1.id})
    assert r.json()["mode"] == "reset"
    u = state(db, rt)["users"][v.code]
    assert not u["disabled"] and "|expired=" not in u["comment"] and "|first=" not in u["comment"]


def test_unused_code_adds_time_counted_at_first_login(client, db, admin):
    h1, d1, rt, v = env(db, admin)
    assert client.post(f"/api/renewals/voucher/{v.id}", json={"plan_id": d1.id}).json()["mode"] == "added"
    now = int(time.time())
    login(db, rt, v.code)
    assert abs(xts(db, rt, v.code) - (now + 86400 + 3600)) <= 2  # nouveau forfait + ancien


def test_router_offline_keeps_renewal_pending_then_applies(client, db, admin, monkeypatch):
    h1, d1, rt, v = env(db, admin)
    login(db, rt, v.code)
    sync_router(db, rt)
    before = xts(db, rt, v.code)

    def offline(*a, **k):
        raise RouterError("connexion impossible")

    monkeypatch.setattr(rensvc, "get_driver", offline)
    r = client.post(f"/api/renewals/voucher/{v.id}", json={"plan_id": h1.id}).json()
    assert r["status"] == "pending" and "connexion" in r["error"]
    assert len(db.execute(select(Sale).where(Sale.voucher_id == v.id)).scalars().all()) == 2  # vente gardée
    monkeypatch.undo()
    sync_router(db, rt)  # le worker réapplique au retour du routeur
    db.expire_all()
    assert db.get(Renewal, r["id"]).status == "applied" and xts(db, rt, v.code) == before + 3600


def test_paid_renewal_concurrent_callbacks_renew_once(db, admin):
    h1, d1, rt, v = env(db, admin)
    login(db, rt, v.code)
    sync_router(db, rt)
    before = xts(db, rt, v.code)
    p = paysvc.create_payment(db, "moncash", d1, rt, "HTG", renew_voucher=v)
    s1, s2 = SessionLocal(), SessionLocal()
    ok = VerifyResult(paid=True, provider_reference="TX-R1")
    paysvc.fulfill(s1, s1.get(Payment, p.id), ok)
    paysvc.fulfill(s2, s2.get(Payment, p.id), ok)
    s1.close(), s2.close()
    db.expire_all()
    assert len(db.execute(select(Renewal)).scalars().all()) == 1
    assert db.get(Payment, p.id).voucher_id is None  # aucun nouveau code créé
    assert len(db.execute(select(Voucher)).scalars().all()) == 1
    assert xts(db, rt, v.code) == before + 86400
    assert not paysvc.reconciliation_report(db)["paid_without_voucher"]


def test_public_renew_form_finds_code_and_rejects_unknown(client, db, admin):
    h1, d1, rt, v = env(db, admin)
    from fastapi.testclient import TestClient

    from app.main import app

    pub = TestClient(app)
    r = pub.post(f"/buy/{rt.id}", data={"plan_id": h1.id, "provider": "demo", "renew_code": "000000x"},
                 follow_redirects=False)
    assert r.status_code == 303 and "introuvable" in r.headers["location"]
    r = pub.post(f"/buy/{rt.id}", data={"plan_id": h1.id, "provider": "demo", "renew_code": v.code},
                 follow_redirects=False)
    assert r.status_code == 303
    assert db.execute(select(Payment)).scalar_one().renew_voucher_id == v.id


def test_reseller_renew_requires_permission_and_charges_wallet(client, db, admin):
    h1, d1, rt, v = env(db, admin)
    rid = client.post("/api/resellers", json={"name": "R", "billing_mode": "prepaid", "commission_percent": "10"}).json()["id"]
    client.post(f"/api/resellers/{rid}/topup", json={"amount_htg": "500"})
    db.add(User(email="r@test.ht", full_name="R", password_hash=hash_password("secret123"), role=Role.reseller, reseller_id=rid))
    db.commit()
    from fastapi.testclient import TestClient

    from app.main import app

    rc = TestClient(app)
    rc.headers["Authorization"] = "Bearer " + rc.post("/api/auth/login", json={"email": "r@test.ht", "password": "secret123"}).json()["access_token"]
    assert rc.post("/api/reseller/renew", json={"code": v.code, "plan_id": d1.id}).status_code == 403
    client.put(f"/api/resellers/{rid}", json={"name": "R", "billing_mode": "prepaid", "commission_percent": "10",
                                              "permissions": {"renew": True}})
    r = rc.post("/api/reseller/renew", json={"code": v.code, "plan_id": d1.id})
    assert r.status_code == 201, r.text
    db.expire_all()
    assert db.get(Reseller, rid).wallet_htg == Decimal("365.00")  # 500 - (150 - 10 %)
    assert rc.post("/api/reseller/renew", json={"code": "nope99", "plan_id": d1.id}).status_code == 404
