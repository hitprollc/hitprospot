"""PayPal Checkout (API Orders v2), en USD.

Doc : https://developer.paypal.com/api/rest/integration/orders-api/api-use-cases/standard/
Identifiants : developer.paypal.com > Apps & Credentials (Sandbox puis Live).
"""
from __future__ import annotations

from decimal import Decimal

import httpx

from ..models import Payment
from .base import CreateResult, PaymentError, PaymentProvider, VerifyResult

HOSTS = {"sandbox": "https://api-m.sandbox.paypal.com", "live": "https://api-m.paypal.com"}


class PayPalProvider(PaymentProvider):
    name = "paypal"
    label = "PayPal"
    currency = "USD"

    def __init__(self, cfg: dict):
        self.client_id, self.secret = cfg.get("client_id") or "", cfg.get("client_secret") or ""
        self.api = HOSTS.get(cfg.get("mode") or "sandbox", HOSTS["sandbox"])

    def is_configured(self) -> bool:
        return bool(self.client_id and self.secret)

    def _token(self, c: httpx.Client) -> str:
        r = c.post(f"{self.api}/v1/oauth2/token", auth=(self.client_id, self.secret), data={"grant_type": "client_credentials"})
        if r.status_code != 200:
            raise PaymentError(f"PayPal : authentification refusée (HTTP {r.status_code})")
        return r.json()["access_token"]

    def create(self, payment: Payment, return_url: str) -> CreateResult:
        if not self.is_configured():
            raise PaymentError("PayPal non configuré")
        sep = "&" if "?" in return_url else "?"
        body = {
            "intent": "CAPTURE",
            "purchase_units": [{
                "reference_id": payment.order_id,
                "custom_id": payment.order_id,
                "description": f"Wi-Fi {payment.plan.name}",
                "amount": {"currency_code": payment.currency, "value": f"{Decimal(payment.amount):.2f}"},
            }],
            "payment_source": {"paypal": {"experience_context": {
                "payment_method_preference": "IMMEDIATE_PAYMENT_REQUIRED",
                "user_action": "PAY_NOW",
                "shipping_preference": "NO_SHIPPING",
                "return_url": f"{return_url}{sep}order={payment.order_id}",
                "cancel_url": f"{return_url}{sep}order={payment.order_id}&cancel=1",
            }}},
        }
        with httpx.Client(timeout=20) as c:
            tok = self._token(c)
            r = c.post(f"{self.api}/v2/checkout/orders", json=body,
                       headers={"Authorization": f"Bearer {tok}", "PayPal-Request-Id": payment.order_id})
        if r.status_code not in (200, 201):
            raise PaymentError(f"PayPal : création refusée (HTTP {r.status_code})")
        o = r.json()
        link = next((l["href"] for l in o.get("links", []) if l.get("rel") in ("payer-action", "approve")), None)
        if not link:
            raise PaymentError("PayPal : lien de paiement absent")
        return CreateResult(redirect_url=link, provider_reference=o["id"])

    def verify(self, payment: Payment, params: dict) -> VerifyResult:
        oid = payment.provider_reference or params.get("token")
        if not oid:
            return VerifyResult(paid=False)
        with httpx.Client(timeout=20) as c:
            h = {"Authorization": f"Bearer {self._token(c)}"}
            o = c.get(f"{self.api}/v2/checkout/orders/{oid}", headers=h).json()
            if o.get("status") == "APPROVED":  # le client a validé : on encaisse
                r = c.post(f"{self.api}/v2/checkout/orders/{oid}/capture", json={},
                           headers={**h, "PayPal-Request-Id": f"cap-{payment.order_id}"})
                if r.status_code in (200, 201):
                    o = r.json()
        unit = (o.get("purchase_units") or [{}])[0]
        captures = (unit.get("payments") or {}).get("captures") or []
        cap = next((x for x in captures if x.get("status") == "COMPLETED"), None)
        ok = bool(
            o.get("status") == "COMPLETED" and cap
            and (unit.get("reference_id") in (payment.order_id, None) or unit.get("custom_id") == payment.order_id)
            and Decimal(cap["amount"]["value"]) >= Decimal(payment.amount)
            and cap["amount"]["currency_code"] == payment.currency
        )
        payer = (o.get("payer") or {}).get("email_address") or ""
        return VerifyResult(paid=ok, provider_reference=oid, payer=payer,
                            raw={"order_id": oid, "status": o.get("status"), "capture_id": cap.get("id") if cap else None})

    def is_final_failure(self, payment: Payment, params: dict) -> bool:
        return bool(params.get("cancel"))

    def test(self) -> str:
        if not self.is_configured():
            raise PaymentError("Client ID et Client Secret PayPal requis")
        with httpx.Client(timeout=20) as c:
            self._token(c)
        return "Identifiants PayPal valides"
