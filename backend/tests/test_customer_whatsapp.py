"""Envoi du code au client par WhatsApp (après paiement en ligne, ou par le vendeur)."""
from decimal import Decimal

from sqlalchemy import select

from app.models import Notification, Payment, Plan, Router, RouterDriver, Voucher
from app.payments.base import VerifyResult
from app.services import integrations
from app.services import notify as nt
from app.services import payments as paysvc
from app.services.settings_store import get_setting, set_setting
from app.services.vouchers import generate_batch, sync_plan_to_router


def setup(db, enabled=True):
    integrations.update(db, "whatsapp", {"phone_number_id": "1234567890", "access_token": "EAAG-secret",
                                         "template": "hitprospot_alerte"})
    set_setting(db, "notifications", {**get_setting(db, "notifications"), "customer_codes": enabled})
    plan = Plan(code="1j", name="1 jour", price_htg=Decimal("100"), price_usd=Decimal("1"))
    rt = Router(name="demo", driver=RouterDriver.demo)
    db.add_all([plan, rt])
    db.commit()
    sync_plan_to_router(db, plan, rt)
    return plan, rt


def fake_send(sent):
    def f(cfg, to, text, client=None):
        sent.append((to, text))
        return "wamid.1"
    return f


def test_phone_normalization():
    assert nt.customer_phone("3700-1234") == "50937001234"
    assert nt.customer_phone("+1 (305) 555-0100") == "13055550100"
    assert nt.customer_phone("client@mail.com") == "" and nt.customer_phone("123") == ""


def test_paid_order_sends_code_once(db, monkeypatch):
    plan, rt = setup(db)
    sent = []
    monkeypatch.setattr(nt, "send_whatsapp", fake_send(sent))
    p = paysvc.create_payment(db, "moncash", plan, rt, "HTG", phone="3700 1234")
    ok = VerifyResult(paid=True, provider_reference="TX-1")
    paysvc.fulfill(db, db.get(Payment, p.id), ok)
    paysvc.fulfill(db, db.get(Payment, p.id), ok)  # 2e confirmation : pas de 2e message
    db.expire_all()
    code = db.get(Voucher, db.get(Payment, p.id).voucher_id).code
    assert len(sent) == 1 and sent[0][0] == "50937001234" and code in sent[0][1]
    n = db.execute(select(Notification).where(Notification.kind == "customer_code")).scalar_one()
    assert n.status == "sent" and code not in n.message  # le code n'est pas conservé en clair dans le journal


def test_disabled_by_default_sends_nothing(db, monkeypatch):
    plan, rt = setup(db, enabled=False)
    sent = []
    monkeypatch.setattr(nt, "send_whatsapp", fake_send(sent))
    p = paysvc.create_payment(db, "moncash", plan, rt, "HTG", phone="37001234")
    paysvc.fulfill(db, db.get(Payment, p.id), VerifyResult(paid=True, provider_reference="TX-2"))
    db.expire_all()
    assert not sent and db.get(Payment, p.id).voucher_id  # le code est remis quand même


def test_meta_error_never_blocks_delivery(db, monkeypatch):
    plan, rt = setup(db)

    def boom(*a, **k):
        raise nt.NotifyError("WhatsApp 400 : bad")
    monkeypatch.setattr(nt, "send_whatsapp", boom)
    p = paysvc.create_payment(db, "moncash", plan, rt, "HTG", phone="37001234")
    paysvc.fulfill(db, db.get(Payment, p.id), VerifyResult(paid=True, provider_reference="TX-3"))
    db.expire_all()
    assert db.get(Payment, p.id).voucher_id
    assert db.execute(select(Notification.status).where(Notification.kind == "customer_code")).scalar() == "failed"


def test_seller_sends_code(client, db, admin, monkeypatch):
    plan, rt = setup(db, enabled=False)  # envoi manuel : indépendant du réglage automatique
    sent = []
    monkeypatch.setattr(nt, "send_whatsapp", fake_send(sent))
    _, vs, _ = generate_batch(db, plan=plan, router=rt, quantity=1, created_by=admin)
    assert client.post(f"/api/vouchers/{vs[0].id}/send-whatsapp", json={"phone": "12-34-56-78-901-234-567"}).status_code == 422
    r = client.post(f"/api/vouchers/{vs[0].id}/send-whatsapp", json={"phone": "+509 3700 1234"})
    assert r.status_code == 200 and sent[0][0] == "50937001234" and vs[0].code in sent[0][1]
