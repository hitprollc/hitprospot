"""Codes promo de l'achat en ligne."""
from datetime import timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import Payment, Plan, PromoCode, Router, RouterDriver, Sale, utcnow
from app.payments.base import VerifyResult
from app.services import payments as paysvc
from app.services.vouchers import sync_plan_to_router


def env(db):
    plan = Plan(code="1j", name="1 jour", price_htg=Decimal("150"), price_usd=Decimal("1.20"))
    other = Plan(code="1s", name="1 semaine", price_htg=Decimal("500"), price_usd=Decimal("4"))
    rt = Router(name="demo", driver=RouterDriver.demo)
    db.add_all([plan, other, rt])
    db.commit()
    for p in (plan, other):
        sync_plan_to_router(db, p, rt)
    return plan, other, rt


def buy(rt, plan, promo):
    return TestClient(app).post(f"/buy/{rt.id}", data={"plan_id": plan.id, "provider": "demo", "promo": promo},
                                follow_redirects=False)


def test_admin_crud_and_validation(client, db):
    plan, other, rt = env(db)
    assert client.post("/api/promos", json={"code": "x"}).status_code == 422
    assert client.post("/api/promos", json={"code": "NOEL"}).status_code == 422  # aucun rabais
    r = client.post("/api/promos", json={"code": " noel 25 ", "percent": 20, "amount_htg": "99"})
    assert r.status_code == 201 and r.json()["code"] == "NOEL25" and float(r.json()["amount_htg"]) == 0
    assert client.post("/api/promos", json={"code": "noel25", "percent": 5}).status_code == 409
    pid = r.json()["id"]
    assert client.put(f"/api/promos/{pid}", json={"code": "NOEL25", "percent": 30}).json()["percent"] == 30
    assert client.delete(f"/api/promos/{pid}").status_code == 204
    assert client.get("/api/promos").json() == []


def test_percent_discount_paid_order_counts_use(client, db):
    plan, other, rt = env(db)
    client.post("/api/promos", json={"code": "NOEL", "percent": 20, "max_uses": 1, "plan_ids": [plan.id]})
    assert "forfait" in buy(rt, other, "noel").headers["location"]  # autre forfait
    r = buy(rt, plan, " noel ")
    assert r.status_code == 303 and "error" not in r.headers["location"]
    p = db.execute(select(Payment)).scalar_one()
    assert p.amount == Decimal("120.00") and p.discount == Decimal("30.00") and p.promo_id
    paysvc.fulfill(db, p, VerifyResult(paid=True, provider_reference="TX-P1"))
    paysvc.fulfill(db, db.get(Payment, p.id), VerifyResult(paid=True, provider_reference="TX-P1"))
    db.expire_all()
    assert db.execute(select(PromoCode)).scalar_one().uses == 1  # une seule fois malgré 2 confirmations
    assert db.execute(select(Sale)).scalar_one().amount_htg == Decimal("120.00")  # le prix payé fait foi
    assert "puis" in buy(rt, plan, "NOEL").headers["location"]  # épuisé
    row = client.get("/api/promos").json()[0]
    assert row["uses"] == 1 and row["discount_htg"] == 30.0 and row["revenue_htg"] == 120.0
    # un code utilisé est désactivé, pas supprimé
    client.delete(f"/api/promos/{row['id']}")
    assert client.get("/api/promos").json()[0]["is_active"] is False


def test_fixed_amount_dates_and_minimum(client, db):
    plan, other, rt = env(db)
    client.post("/api/promos", json={"code": "MOINS50", "amount_htg": "50"})
    client.post("/api/promos", json={"code": "GRATUIT", "percent": 100})
    client.post("/api/promos", json={"code": "FINI", "percent": 10, "ends_at": (utcnow() - timedelta(days=1)).isoformat()})
    assert "trop" in buy(rt, plan, "GRATUIT").headers["location"]
    assert "expir" in buy(rt, plan, "FINI").headers["location"]
    assert "invalide" in buy(rt, plan, "INCONNU").headers["location"]
    assert "error" not in buy(rt, plan, "moins50").headers["location"]
    assert db.execute(select(Payment)).scalar_one().amount == Decimal("100.00")
