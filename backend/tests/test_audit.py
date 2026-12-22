"""Tests de régression de l'audit de sécurité (paiements, synchro hors ligne, anti-partage, accès)."""
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.mikrotik.demo import DemoDriver
from app.models import (
    Payment, PaymentEvent, PaymentStatus, Plan, Router, RouterDriver, Sale, SecurityEvent, User, Voucher,
    VoucherStatus, utcnow,
)
from app.payments.base import VerifyResult
from app.services import payments as paysvc
from app.services.sync import sync_router
from app.services.vouchers import generate_batch, sync_plan_to_router


def env(db, lock_mac=False, validity=3600):
    plan = Plan(code="1h", name="1 h", validity_seconds=validity, price_htg=Decimal("50"), price_usd=Decimal("0.5"),
                lock_mac=lock_mac)
    router = Router(name="demo", driver=RouterDriver.demo)
    db.add_all([plan, router])
    db.commit()
    sync_plan_to_router(db, plan, router)
    return plan, router


# --- 1. Paiements ------------------------------------------------------------------------
def test_concurrent_callbacks_issue_one_voucher(db):
    plan, router = env(db)
    p = paysvc.create_payment(db, "moncash", plan, router, "HTG")
    # deux « callbacks » qui ont chacun chargé la commande encore en attente
    s1, s2 = SessionLocal(), SessionLocal()
    p1, p2 = s1.get(Payment, p.id), s2.get(Payment, p.id)
    ok = VerifyResult(paid=True, provider_reference="TX-1")
    paysvc.fulfill(s1, p1, ok)
    paysvc.fulfill(s2, p2, ok)
    s1.close(), s2.close()
    db.expire_all()
    assert db.execute(select(Voucher)).scalars().all().__len__() == 1
    assert db.execute(select(Sale).where(Sale.payment_id == p.id)).scalars().all().__len__() == 1
    assert db.get(Payment, p.id).voucher_id


def test_paid_status_rolled_back_if_voucher_creation_fails(db, monkeypatch):
    plan, router = env(db)
    p = paysvc.create_payment(db, "moncash", plan, router, "HTG")

    def boom(*a, **k):
        raise RuntimeError("panne base")

    monkeypatch.setattr(paysvc, "create_batch_records", boom)
    with pytest.raises(RuntimeError):
        paysvc.fulfill(db, p, VerifyResult(paid=True, provider_reference="TX-2"))
    db.expire_all()
    p = db.get(Payment, p.id)
    assert p.status == PaymentStatus.pending and p.voucher_id is None  # jamais « payé sans code »
    assert db.execute(select(PaymentEvent).where(PaymentEvent.event == "fulfill_error")).first()
    monkeypatch.undo()
    paysvc.fulfill(db, p, VerifyResult(paid=True, provider_reference="TX-2"))  # nouvelle tentative OK
    assert db.get(Payment, p.id).voucher_id


def test_reconcile_recovers_paid_without_voucher(db):
    plan, router = env(db)
    p = paysvc.create_payment(db, "stripe", plan, router, "USD")
    p.status = PaymentStatus.paid  # donnée héritée de l'ancienne version
    db.commit()
    assert paysvc.reconciliation_report(db)["paid_without_voucher"]
    assert paysvc.reconcile(db)["recovered"] == 1
    v = db.get(Voucher, db.get(Payment, p.id).voucher_id)
    assert v.pushed and v.price_usd == Decimal("0.5")
    assert paysvc.reconcile(db)["recovered"] == 0


def test_provider_reference_cannot_confirm_two_orders(db):
    plan, router = env(db)
    a = paysvc.create_payment(db, "moncash", plan, router, "HTG")
    b = paysvc.create_payment(db, "moncash", plan, router, "HTG")
    paysvc.fulfill(db, a, VerifyResult(paid=True, provider_reference="TX-SAME"))
    paysvc.fulfill(db, b, VerifyResult(paid=True, provider_reference="TX-SAME"))
    assert db.get(Payment, b.id).status == PaymentStatus.pending
    assert db.execute(select(PaymentEvent).where(PaymentEvent.event == "reference_reused")).first()


def test_late_confirmation_after_cancel_still_issues_code(db):
    plan, router = env(db)
    p = paysvc.create_payment(db, "paypal", plan, router, "USD")
    p.status = PaymentStatus.cancelled
    db.commit()
    paysvc.fulfill(db, p, VerifyResult(paid=True, provider_reference="CAP-1"), keep_pending=True)
    assert db.get(Payment, p.id).status == PaymentStatus.paid and db.get(Payment, p.id).voucher_id


def test_result_page_requires_buyer_token(client, db):
    plan, router = env(db)
    client.put("/api/settings/portal", json={"online_payment": True})
    r = client.post(f"/buy/{router.id}", data={"plan_id": plan.id, "provider": "demo", "phone": "+509 3711-2233"},
                    follow_redirects=False)
    p = db.execute(select(Payment)).scalar_one()
    assert "hps_pay" in r.headers.get("set-cookie", "") and p.access_token in r.headers["location"]
    client.cookies.clear()
    # retour sans jeton : refusé pour le paiement démo
    assert client.get(f"/api/public/payments/demo/return?order={p.order_id}&result=success").status_code == 404
    client.get(f"/api/public/payments/demo/return?order={p.order_id}&result=success&t={p.access_token}")
    db.expire_all()
    code = db.get(Voucher, db.get(Payment, p.id).voucher_id).code
    anon = client.get(f"/buy/result/{p.order_id}").text
    assert code not in anon and "claim" in anon
    assert code in client.get(f"/buy/result/{p.order_id}?t={p.access_token}").text
    bad = client.post(f"/buy/result/{p.order_id}/claim", data={"phone": "50900000000"}, follow_redirects=False)
    assert "error=1" in bad.headers["location"]
    good = client.post(f"/buy/result/{p.order_id}/claim", data={"phone": "37112233"}, follow_redirects=False)
    assert p.access_token in good.headers["location"]
    assert r.headers.get("cache-control") == "no-store"


def test_natcash_never_offered(db, monkeypatch):
    from app.payments.registry import enabled_providers
    from app.services import integrations
    from app.services.settings_store import set_setting
    set_setting(db, "payments", {"natcash_enabled": True})
    monkeypatch.setattr(integrations, "get", lambda db, name: {"api_url": "https://x", "api_key": "k", "secret": "s"})
    assert "natcash" not in enabled_providers(db)


# --- 2. VPS injoignable --------------------------------------------------------------------
def test_sale_kept_when_vps_down_for_whole_validity(db, admin):
    plan, router = env(db)
    _, vs, _ = generate_batch(db, plan=plan, router=router, quantity=1, created_by=admin)
    drv = DemoDriver(db, router.id)
    u = drv.st["users"][vs[0].code]
    drv._login(vs[0].code, u)
    drv._expire(vs[0].code)  # le routeur expire le code seul (VPS hors ligne tout ce temps)
    drv._save()
    assert DemoDriver(db, router.id)._login(vs[0].code, u) is False  # code désactivé : refusé
    rep = sync_router(db, router)  # le VPS revient
    v = db.get(Voucher, vs[0].id)
    assert rep["activated"] == 1 and v.status == VoucherStatus.expired and v.first_login_at
    assert db.execute(select(Sale).where(Sale.voucher_id == v.id)).scalar_one()
    assert vs[0].code not in DemoDriver(db, router.id).st["users"]  # nettoyé après enregistrement
    sync_router(db, router)
    assert len(db.execute(select(Sale)).scalars().all()) == 1  # pas de doublon


def test_unsynced_router_clock_does_not_expire_code(db, admin):
    plan, router = env(db)
    _, vs, _ = generate_batch(db, plan=plan, router=router, quantity=1, created_by=admin)
    drv = DemoDriver(db, router.id)
    # redémarrage après coupure : horloge en 1970, démarrage différé (|pend=)
    drv.st["users"][vs[0].code]["comment"] += "|first=1970-01-02 00:00:10|pend=3600/01:00:00"
    drv._save()
    sync_router(db, router)
    v = db.get(Voucher, vs[0].id)
    assert v.status == VoucherStatus.active and v.first_login_at > utcnow() - timedelta(minutes=1)
    assert v.expires_at > utcnow() + timedelta(minutes=55)
    assert vs[0].code in DemoDriver(db, router.id).st["users"]


def test_scripts_installed_on_router(db):
    _, router = env(db)
    st = DemoDriver(db, router.id).st
    assert {"hps-start", "hps-expire", "hps-guard"} <= set(st["scripts"]) and "hps-guard" in st["schedulers"]


# --- 5. Anti-partage --------------------------------------------------------------------
def test_mac_lock_blocks_other_device_and_can_be_reset(client, db, admin):
    plan, router = env(db, lock_mac=True)
    _, vs, _ = generate_batch(db, plan=plan, router=router, quantity=1, created_by=admin)
    code = vs[0].code
    drv = DemoDriver(db, router.id)
    assert drv._login(code, drv.st["users"][code], mac="AA:AA:AA:AA:AA:01")
    assert not drv._login(code, drv.st["users"][code], mac="BB:BB:BB:BB:BB:02")
    drv._save()
    sync_router(db, router)
    v = db.get(Voucher, vs[0].id)
    assert v.bound_mac == "AA:AA:AA:AA:AA:01"
    ev = db.execute(select(SecurityEvent)).scalars().all()
    assert len(ev) == 1 and ev[0].kind == "mac_mismatch" and ev[0].mac == "BB:BB:BB:BB:BB:02"
    sync_router(db, router)
    assert len(db.execute(select(SecurityEvent)).scalars().all()) == 1  # pas de doublon
    assert client.get("/api/security/events").json()["total"] == 1
    assert client.post(f"/api/vouchers/{v.id}/reset-device").json()["bound_mac"] == ""
    db.expire_all()
    drv = DemoDriver(db, router.id)
    assert drv._login(code, drv.st["users"][code], mac="BB:BB:BB:BB:BB:02")  # nouvel appareil accepté


def test_lock_mac_requires_single_device(client):
    r = client.post("/api/plans", json={"code": "x", "name": "x", "shared_users": 2, "lock_mac": True})
    assert r.status_code == 422


def test_security_script_and_audit():
    from app.mikrotik.security import audit_router, security_script
    s = security_script(lan_interface="ether2", ttl_enforce=True, mgmt_networks="10.66.0.0/24")
    for needle in ("hps-private", "192.168.0.0/16", "/ipv6 firewall filter", "fasttrack-connection", "ttl=equal:63",
                   "new-ttl=set:1", "dst-port=21,22,23,8291,8728,8729", "winbox address=10.66.0.0/24"):
        assert needle in s

    class Fake:
        data = {
            "/system/resource": {"version": "7.11.2 (stable)"},
            "/system/ntp/client": {"status": "synchronized"},
            "/system/script": [{"name": "hps-start"}, {"name": "hps-expire"}, {"name": "hps-guard"}],
            "/system/scheduler": [{"name": "hps-guard"}],
            "/ip/firewall/filter": [{"action": "fasttrack-connection", "disabled": "false"}],
            "/ipv6/address": [{"address": "2605:59c8::1/64"}],
            "/ipv6/firewall/filter": [],
            "/ip/service": [{"name": "telnet", "disabled": "false", "address": ""}],
        }

        def read(self, path):
            from app.mikrotik.base import RouterError
            if path not in self.data:
                raise RouterError("no such command")
            return self.data[path]

    res = {c["id"]: c["ok"] for c in audit_router(Fake())}
    assert res["version"] is False and res["ntp"] is True and res["scripts"] is True
    assert res["fasttrack"] is False and res["ipv6"] is False and res["services"] is False


# --- 4. Accès ---------------------------------------------------------------------------
def test_account_lockout_shared_between_ips(client, db):
    from app.services.ratelimit import ip_login_limiter, login_limiter
    for _ in range(5):
        login_limiter.hits.clear(), ip_login_limiter.hits.clear()  # comme si chaque essai venait d'une autre IP
        r = client.post("/api/auth/login", json={"email": "admin@test.ht", "password": "bad"})
        assert r.status_code == 401
    login_limiter.hits.clear(), ip_login_limiter.hits.clear()
    r = client.post("/api/auth/login", json={"email": "admin@test.ht", "password": "secret123"})
    assert r.status_code == 429  # verrouillé même avec le bon mot de passe
    db.expire_all()
    u = db.execute(select(User).where(User.email == "admin@test.ht")).scalar_one()
    u.locked_until = utcnow() - timedelta(seconds=1)
    db.commit()
    assert client.post("/api/auth/login", json={"email": "admin@test.ht", "password": "secret123"}).status_code == 200
    login_limiter.hits.clear(), ip_login_limiter.hits.clear()


def test_password_change_revokes_tokens(client, db):
    assert client.get("/api/auth/me").status_code == 200
    r = client.post("/api/auth/password", json={"current_password": "secret123", "new_password": "nouveau-mdp-123"})
    assert r.status_code == 204
    assert client.get("/api/auth/me").status_code == 401  # ancien jeton révoqué


def test_reseller_account_must_be_linked(client):
    r = client.post("/api/users", json={"email": "r@test.ht", "password": "secret1234", "role": "reseller"})
    assert r.status_code == 422


def test_https_required_in_production(client, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "env", "production")
    r = client.get("/api/auth/me")
    assert r.status_code == 403 and "HTTPS" in r.json()["detail"]
    assert client.get("/api/health").status_code == 200


def test_plain_http_router_api_refused_in_production(monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "env", "production")
    from app.api.routers import _check_tls
    from app.schemas import RouterIn
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        _check_tls(RouterIn(name="r", use_tls=False))
