"""Rapports comptables, dépenses, exports Excel/PDF et relevé revendeur."""
import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.main import app
from app.models import Plan, Role, Router, RouterDriver, Sale, User
from app.security import hash_password
from app.services.accounting import TZ, bounds


def env(db):
    plan = Plan(code="1j", name="1 jour", price_htg=Decimal("150"), price_usd=Decimal("1.2"))
    rt = Router(name="Lakay", driver=RouterDriver.demo)
    db.add_all([plan, rt])
    db.commit()
    return plan, rt


def at(d, h=12):
    return datetime(d.year, d.month, d.day, h, 0, tzinfo=TZ).astimezone(UTC)


def test_summary_profit_and_local_day_bounds(client, db):
    plan, rt = env(db)
    rid = client.post("/api/resellers", json={"name": "Ti Boutik", "commission_percent": "10"}).json()["id"]
    day = datetime.now(TZ).date().replace(day=1)
    db.add_all([
        Sale(plan_id=plan.id, router_id=rt.id, channel="cash", amount_htg=Decimal("150"), created_at=at(day)),
        Sale(plan_id=plan.id, router_id=rt.id, reseller_id=rid, channel="reseller", amount_htg=Decimal("150"),
             commission_htg=Decimal("15"), created_at=at(day, 23)),  # 23 h à Haïti = lendemain en UTC
        Sale(plan_id=plan.id, router_id=rt.id, channel="stripe", amount_usd=Decimal("1.2"), created_at=at(day)),
        Sale(plan_id=plan.id, router_id=rt.id, channel="cash", amount_htg=Decimal("999"), created_at=at(day - timedelta(days=1))),
    ])
    db.commit()
    assert client.post("/api/reports/expenses", json={"spent_on": str(day), "category": "Starlink", "amount_usd": "0"}).status_code == 422
    assert client.post("/api/reports/expenses", json={"spent_on": str(day), "category": "Starlink", "amount_htg": "100",
                                                      "router_id": rt.id}).status_code == 201
    r = client.get("/api/reports/summary", params={"date_from": str(day), "date_to": str(day)}).json()
    assert r["sales"] == {"count": 3, "htg": 300.0, "usd": 1.2}
    assert r["commissions_htg"] == 15.0 and r["expenses"]["htg"] == 100.0
    assert r["net"]["htg"] == 185.0 and r["net"]["usd"] == 1.2
    assert r["daily"][0]["count"] == 3 and r["expenses"]["by_category"][0]["category"] == "starlink"
    assert {g["name"] for g in r["by_reseller"]} == {"Ti Boutik", "Direct"}
    a, b = bounds(day, day)
    assert (b - a) == timedelta(days=1) and a.astimezone(TZ).hour == 0
    assert client.get("/api/reports/summary", params={"date_from": "2026-12-10", "date_to": "2026-12-01"}).status_code == 422


def test_exports_and_permissions(client, db):
    plan, rt = env(db)
    db.add(Sale(plan_id=plan.id, router_id=rt.id, channel="cash", amount_htg=Decimal("150")))
    db.commit()
    x = client.get("/api/reports/export", params={"fmt": "xlsx", "lang": "ht"})
    assert x.status_code == 200 and "attachment" in x.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames[0] == "Rezime" and wb["Detay lavant yo"].max_row == 4
    p = client.get("/api/reports/export", params={"fmt": "pdf"})
    assert p.status_code == 200 and p.content.startswith(b"%PDF")
    db.add(User(email="op@test.ht", password_hash=hash_password("secret123"), role=Role.operator))
    db.commit()
    op = TestClient(app)
    op.headers["Authorization"] = "Bearer " + op.post("/api/auth/login", json={"email": "op@test.ht", "password": "secret123"}).json()["access_token"]
    assert op.get("/api/reports/summary").status_code == 200
    assert op.post("/api/reports/expenses", json={"spent_on": "2026-12-01", "amount_htg": "5"}).status_code == 403


def test_reseller_statement(client, db):
    rid = client.post("/api/resellers", json={"name": "R", "billing_mode": "prepaid", "commission_percent": "10"}).json()["id"]
    client.post(f"/api/resellers/{rid}/topup", json={"amount_htg": "500"})
    st = client.get(f"/api/reports/resellers/{rid}/statement", params={"fmt": "json"}).json()
    assert st["opening"]["wallet_htg"] == 0 and st["closing"]["wallet_htg"] == 500.0
    assert st["by_kind"][0]["kind"] == "topup"
    assert client.get(f"/api/reports/resellers/{rid}/statement").content.startswith(b"%PDF")
    db.add(User(email="r@test.ht", password_hash=hash_password("secret123"), role=Role.reseller, reseller_id=rid))
    db.commit()
    rc = TestClient(app)
    rc.headers["Authorization"] = "Bearer " + rc.post("/api/auth/login", json={"email": "r@test.ht", "password": "secret123"}).json()["access_token"]
    assert rc.get("/api/reseller/statement").content.startswith(b"%PDF")
    assert rc.get(f"/api/reports/resellers/{rid}/statement").status_code == 403
