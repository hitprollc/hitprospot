import json
from decimal import Decimal

import httpx
import pytest

from app.models import Payment, PaymentStatus, Plan, Router, RouterDriver
from app.payments.cashapp import CashAppProvider
from app.payments.paypal import PayPalProvider
from app.payments.stripe import StripeProvider
from app.services.payments import check_pending, create_payment
from app.services.vouchers import sync_plan_to_router

_RealClient = httpx.Client


@pytest.fixture()
def mock_http(monkeypatch):
    """Remplace httpx.Client par un transport simulé ; handler défini par le test."""
    state = {"handler": None, "calls": []}

    def factory(*a, **kw):
        kw.pop("transport", None)

        def h(req):
            state["calls"].append(req)
            return state["handler"](req)
        return _RealClient(*a, transport=httpx.MockTransport(h), **kw)

    monkeypatch.setattr(httpx, "Client", factory)
    return state


@pytest.fixture()
def env(db):
    plan = Plan(code="1j", name="1 jour", validity_seconds=86400, price_htg=Decimal("75"), price_usd=Decimal("0.60"))
    router = Router(name="demo", driver=RouterDriver.demo)
    db.add_all([plan, router])
    db.commit()
    sync_plan_to_router(db, plan, router)
    return plan, router


def test_stripe_create_and_verify(db, env, mock_http):
    plan, router = env
    pay = create_payment(db, "stripe", plan, router, "USD")
    prov = StripeProvider({"secret_key": "sk_test_123"})

    def h(req):
        if req.method == "POST":
            body = dict(x.split("=", 1) for x in req.content.decode().split("&"))
            assert body["line_items%5B0%5D%5Bprice_data%5D%5Bunit_amount%5D"] == "60"
            return httpx.Response(200, json={"id": "cs_1", "url": "https://checkout.stripe.com/c/cs_1"})
        return httpx.Response(200, json={"payment_status": "paid", "client_reference_id": pay.order_id, "amount_total": 60, "currency": "usd"})
    mock_http["handler"] = h
    res = prov.create(pay, "https://x/ret")
    assert res.redirect_url.startswith("https://checkout.stripe.com") and res.provider_reference == "cs_1"
    pay.provider_reference = "cs_1"
    assert prov.verify(pay, {}).paid
    mock_http["handler"] = lambda r: httpx.Response(200, json={"payment_status": "paid", "client_reference_id": "AUTRE", "amount_total": 60, "currency": "usd"})
    assert not prov.verify(pay, {}).paid  # une autre commande ne valide pas celle-ci


def test_paypal_capture(db, env, mock_http):
    plan, router = env
    pay = create_payment(db, "paypal", plan, router, "USD")
    pay.provider_reference = "PP1"
    done = {"captured": False}

    def h(req):
        p = req.url.path
        if p.endswith("/oauth2/token"):
            return httpx.Response(200, json={"access_token": "t"})
        unit = {"reference_id": pay.order_id, "payments": {"captures": [{"id": "C1", "status": "COMPLETED", "amount": {"value": "0.60", "currency_code": "USD"}}]}}
        if p.endswith("/capture"):
            done["captured"] = True
            return httpx.Response(201, json={"id": "PP1", "status": "COMPLETED", "purchase_units": [unit]})
        return httpx.Response(200, json={"id": "PP1", "status": "APPROVED", "purchase_units": [{"reference_id": pay.order_id}]})
    mock_http["handler"] = h
    r = PayPalProvider({"client_id": "a", "client_secret": "b"}).verify(pay, {})
    assert done["captured"] and r.paid and r.raw["capture_id"] == "C1"


def test_cashapp_square(db, env, mock_http):
    plan, router = env
    pay = create_payment(db, "cashapp", plan, router, "USD")
    prov = CashAppProvider({"access_token": "sq", "location_id": "L1"})

    def h(req):
        if req.method == "POST":
            body = json.loads(req.content)
            assert body["checkout_options"]["accepted_payment_methods"]["cash_app_pay"] is True
            assert body["quick_pay"]["price_money"] == {"amount": 60, "currency": "USD"}
            return httpx.Response(200, json={"payment_link": {"url": "https://square.link/u/x", "order_id": "O1"}})
        return httpx.Response(200, json={"order": {"state": "OPEN", "tenders": [{"id": "T1"}], "total_money": {"amount": 60, "currency": "USD"},
                                                   "net_amount_due_money": {"amount": 0, "currency": "USD"}}})
    mock_http["handler"] = h
    res = prov.create(pay, "https://x/ret")
    pay.provider_reference = res.provider_reference
    assert res.provider_reference == "O1" and prov.verify(pay, {}).paid


def test_check_pending_confirms_stripe(client, db, env, mock_http):
    plan, router = env
    client.put("/api/integrations/stripe", json={"secret_key": "sk_test_abc12345"})
    pay = create_payment(db, "stripe", plan, router, "USD")
    pay.provider_reference = "cs_9"
    db.commit()
    mock_http["handler"] = lambda r: httpx.Response(200, json={"payment_status": "paid", "client_reference_id": pay.order_id, "amount_total": 60, "currency": "usd"})
    assert check_pending(db) == 1
    db.refresh(pay)
    assert pay.status == PaymentStatus.paid and pay.voucher_id
    assert client.get("/api/sales?channel=stripe").json()["sum_usd"] == 0.6


def test_zelle_manual_flow(client, db, env):
    plan, router = env
    client.put("/api/integrations/zelle", json={"recipient": "pay@hitprospot.com", "recipient_name": "HitPro LLC"})
    client.put("/api/settings/payments", json={"zelle_enabled": True})
    client.put("/api/settings/portal", json={"online_payment": True})
    assert "Zelle" in client.get(f"/buy/{router.id}").text
    r = client.post(f"/buy/{router.id}", data={"plan_id": plan.id, "provider": "zelle"}, follow_redirects=False)
    assert r.headers["location"].startswith("/buy/manual/")
    order = r.headers["location"].rsplit("/", 1)[1]
    page = client.get(r.headers["location"]).text
    assert "pay@hitprospot.com" in page and "0.60 USD" in page and order in page
    client.post(f"/buy/manual/{order}", data={"payer_name": "Jean", "confirmation": "ZL123"}, follow_redirects=False)
    items = client.get("/api/payments?status=pending").json()["items"]
    assert items[0]["payer_name"] == "Jean" and items[0]["declared"]
    pid = items[0]["id"]
    assert client.post(f"/api/payments/{pid}/check").status_code == 400  # manuel : pas de vérif auto
    ok = client.post(f"/api/payments/{pid}/approve").json()
    assert ok["status"] == "paid" and ok["voucher_id"]
    assert client.post(f"/api/payments/{pid}/approve").status_code == 409  # pas de double validation
    assert "letter-spacing:6px" in client.get(f"/buy/result/{order}").text  # le code s'affiche au client


def test_usd_price_required(client, db, env):
    plan, router = env
    plan.price_usd = Decimal("0")
    db.commit()
    client.put("/api/integrations/zelle", json={"recipient": "pay@x.com"})
    client.put("/api/settings/payments", json={"zelle_enabled": True})
    r = client.post(f"/buy/{router.id}", data={"plan_id": plan.id, "provider": "zelle"}, follow_redirects=False)
    assert "error=" in r.headers["location"]
