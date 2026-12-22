"""Module 1 : revendeurs (portefeuille prépayé, commissions par forfait, permissions, espace revendeur)."""
from decimal import Decimal

from sqlalchemy import select

from app.models import Plan, Reseller, ResellerTransaction, Role, Router, RouterDriver, Sale, User, Voucher
from app.security import hash_password
from app.services.vouchers import sync_plan_to_router


def setup(db, client, **reseller):
    p1 = Plan(code="1h", name="1 h", validity_seconds=3600, price_htg=Decimal("100"), price_usd=Decimal("1"))
    p2 = Plan(code="1j", name="1 jour", validity_seconds=86400, price_htg=Decimal("250"), price_usd=Decimal("2"))
    rt = Router(name="demo", driver=RouterDriver.demo)
    db.add_all([p1, p2, rt])
    db.commit()
    for p in (p1, p2):
        sync_plan_to_router(db, p, rt)
    body = {"name": "Boutik Jak", "commission_percent": "10", **reseller}
    r = client.post("/api/resellers", json=body)
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    db.add(User(email="jak@test.ht", full_name="Jak", password_hash=hash_password("secret123"), role=Role.reseller,
                reseller_id=rid))
    db.commit()
    from fastapi.testclient import TestClient

    from app.main import app

    rc = TestClient(app)
    tok = rc.post("/api/auth/login", json={"email": "jak@test.ht", "password": "secret123"}).json()["access_token"]
    rc.headers["Authorization"] = f"Bearer {tok}"
    return p1, p2, rt, rid, rc


def test_prepaid_wallet_debited_and_refused_when_insufficient(db, client):
    p1, p2, rt, rid, rc = setup(db, client, billing_mode="prepaid", plan_commissions={})
    # sans recharge : refusé, aucun code créé
    r = rc.post("/api/reseller/batches", json={"plan_id": p1.id, "router_id": rt.id, "quantity": 2})
    assert r.status_code == 400 and "insuffisant" in r.json()["detail"]
    assert db.execute(select(Voucher)).first() is None
    assert client.post(f"/api/resellers/{rid}/topup", json={"amount_htg": "200"}).status_code == 200
    r = rc.post("/api/reseller/batches", json={"plan_id": p1.id, "router_id": rt.id, "quantity": 2})
    assert r.status_code == 201, r.text
    db.expire_all()
    res = db.get(Reseller, rid)
    assert res.wallet_htg == Decimal("20.00")  # 200 - 2 × (100 - 10 %)
    # la vente ne crée pas de dette pour un prépayé
    rc_sell = rc.post("/api/reseller/sell", json={"plan_id": p1.id, "router_id": rt.id})
    assert rc_sell.status_code == 201, rc_sell.text
    db.expire_all()
    assert db.get(Reseller, rid).balance_htg == 0
    assert db.get(Reseller, rid).wallet_htg == Decimal("20.00")  # pris dans le stock déjà payé
    kinds = [t.kind for t in db.execute(select(ResellerTransaction).order_by(ResellerTransaction.id)).scalars()]
    assert kinds == ["topup", "purchase", "sale"]


def test_postpaid_sale_increases_balance_with_plan_commission(db, client):
    p1, p2, rt, rid, rc = setup(db, client, plan_commissions={})
    client.put(f"/api/resellers/{rid}", json={"name": "Boutik Jak", "commission_percent": "10",
                                              "plan_commissions": {str(p2.id): "20"}})
    r = rc.post("/api/reseller/sell", json={"plan_id": p2.id, "router_id": rt.id})
    assert r.status_code == 201, r.text
    db.expire_all()
    sale = db.execute(select(Sale)).scalar_one()
    assert sale.commission_htg == Decimal("50.00") and sale.channel == "reseller"
    assert db.get(Reseller, rid).balance_htg == Decimal("200.00")
    client.post(f"/api/resellers/{rid}/settle", json={"amount_htg": "200", "note": "versé"})
    db.expire_all()
    assert db.get(Reseller, rid).balance_htg == 0
    tx = client.get(f"/api/resellers/{rid}/transactions").json()["items"]
    assert [t["kind"] for t in tx] == ["settlement", "sale"] and tx[0]["balance_after"] == "0.00"


def test_permissions_enforced(db, client):
    p1, p2, rt, rid, rc = setup(db, client, permissions={"generate": False, "sell": True, "plan_ids": [], "max_batch": 5})
    assert rc.post("/api/reseller/batches", json={"plan_id": p1.id, "router_id": rt.id, "quantity": 1}).status_code == 403
    client.put(f"/api/resellers/{rid}", json={"name": "Boutik Jak", "permissions": {"generate": True, "max_batch": 5,
                                                                                    "plan_ids": [p1.id]}})
    assert rc.post("/api/reseller/batches", json={"plan_id": p1.id, "router_id": rt.id, "quantity": 6}).status_code == 403
    assert rc.post("/api/reseller/batches", json={"plan_id": p2.id, "router_id": rt.id, "quantity": 1}).status_code == 403
    assert rc.post("/api/reseller/batches", json={"plan_id": p1.id, "router_id": rt.id, "quantity": 5}).status_code == 201
    me = rc.get("/api/reseller/me").json()
    assert [p["id"] for p in me["plans"]] == [p1.id] and me["plans"][0]["stock"] == 5
    # sessions : refusé sans la permission, admin-only endpoints refusés
    assert rc.get("/api/sessions").status_code == 403
    assert rc.post(f"/api/resellers/{rid}/topup", json={"amount_htg": "999"}).status_code == 403
    assert rc.get(f"/api/resellers/{rid}/transactions").status_code == 403


def test_deleting_unused_prepaid_code_refunds_wallet(db, client):
    p1, p2, rt, rid, rc = setup(db, client, billing_mode="prepaid")
    client.post(f"/api/resellers/{rid}/topup", json={"amount_htg": "90"})
    assert rc.post("/api/reseller/batches", json={"plan_id": p1.id, "router_id": rt.id, "quantity": 1}).status_code == 201
    v = db.execute(select(Voucher)).scalar_one()
    assert client.delete(f"/api/vouchers/{v.id}").status_code == 204
    db.expire_all()
    assert db.get(Reseller, rid).wallet_htg == Decimal("90.00")


def test_credit_limit_allows_negative_wallet(db, client):
    p1, p2, rt, rid, rc = setup(db, client, billing_mode="prepaid", credit_limit_htg="100")
    assert rc.post("/api/reseller/batches", json={"plan_id": p1.id, "router_id": rt.id, "quantity": 1}).status_code == 201
    assert rc.post("/api/reseller/batches", json={"plan_id": p1.id, "router_id": rt.id, "quantity": 1}).status_code == 400
    db.expire_all()
    assert db.get(Reseller, rid).wallet_htg == Decimal("-90.00")
