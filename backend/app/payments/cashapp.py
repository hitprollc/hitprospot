"""Cash App Pay via Square (lien de paiement hébergé par Square, Cash App activé), en USD.

Doc : https://developer.squareup.com/docs/checkout-api/quick-pay-checkout
Identifiants : developer.squareup.com > Applications > Credentials (Access token) et Locations (Location ID).
Après paiement, la commande Square reçoit un « tender » : c'est ce que l'on vérifie.
"""
from __future__ import annotations

from decimal import Decimal

import httpx

from ..models import Payment
from .base import CreateResult, PaymentError, PaymentProvider, VerifyResult

HOSTS = {"sandbox": "https://connect.squareupsandbox.com", "live": "https://connect.squareup.com"}
SQUARE_VERSION = "2025-01-23"


class CashAppProvider(PaymentProvider):
    name = "cashapp"
    label = "Cash App"
    currency = "USD"

    def __init__(self, cfg: dict):
        self.token, self.location = cfg.get("access_token") or "", cfg.get("location_id") or ""
        self.api = HOSTS.get(cfg.get("mode") or "sandbox", HOSTS["sandbox"])

    def is_configured(self) -> bool:
        return bool(self.token and self.location)

    def _client(self) -> httpx.Client:
        return httpx.Client(base_url=self.api, timeout=20, headers={
            "Authorization": f"Bearer {self.token}", "Square-Version": SQUARE_VERSION, "Content-Type": "application/json"})

    def create(self, payment: Payment, return_url: str) -> CreateResult:
        if not self.is_configured():
            raise PaymentError("Cash App (Square) non configuré")
        cents = int((Decimal(payment.amount) * 100).to_integral_value())
        sep = "&" if "?" in return_url else "?"
        body = {
            "idempotency_key": payment.order_id,
            "quick_pay": {"name": f"Wi-Fi {payment.plan.name}", "price_money": {"amount": cents, "currency": payment.currency},
                          "location_id": self.location},
            "checkout_options": {"redirect_url": f"{return_url}{sep}order={payment.order_id}",
                                 "accepted_payment_methods": {"cash_app_pay": True}},
            "payment_note": payment.order_id,
        }
        with self._client() as c:
            r = c.post("/v2/online-checkout/payment-links", json=body)
        if r.status_code != 200:
            raise PaymentError(f"Square : {(r.json().get('errors') or [{}])[0].get('detail', r.status_code)}")
        link = r.json()["payment_link"]
        return CreateResult(redirect_url=link["url"], provider_reference=link["order_id"])

    def verify(self, payment: Payment, params: dict) -> VerifyResult:
        oid = payment.provider_reference
        if not oid:
            return VerifyResult(paid=False)
        with self._client() as c:
            r = c.get(f"/v2/orders/{oid}")
        if r.status_code != 200:
            return VerifyResult(paid=False, raw={"http": r.status_code})
        o = r.json().get("order", {})
        cents = int((Decimal(payment.amount) * 100).to_integral_value())
        total = o.get("total_money") or {}
        due = (o.get("net_amount_due_money") or {}).get("amount", total.get("amount"))
        ok = bool(o.get("tenders")) and o.get("state") in ("OPEN", "COMPLETED") and int(total.get("amount") or 0) >= cents \
            and total.get("currency") == payment.currency and int(due or 0) == 0
        return VerifyResult(paid=ok, provider_reference=oid,
                            raw={"order_id": oid, "state": o.get("state"), "tenders": [t.get("id") for t in o.get("tenders") or []]})

    def test(self) -> str:
        if not self.is_configured():
            raise PaymentError("Access token et Location ID Square requis")
        with self._client() as c:
            r = c.get(f"/v2/locations/{self.location}")
        if r.status_code != 200:
            raise PaymentError(f"Square : {(r.json().get('errors') or [{}])[0].get('detail', r.status_code)}")
        return f"Square OK : {r.json()['location'].get('name', self.location)}"
