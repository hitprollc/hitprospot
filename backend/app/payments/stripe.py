"""Stripe Checkout (carte bancaire, Apple Pay, Google Pay…), en USD.

Doc : https://docs.stripe.com/api/checkout/sessions
Clé : Dashboard Stripe > Developers > API keys > Secret key (sk_test_… pour les essais, sk_live_… en production).
"""
from __future__ import annotations

from decimal import Decimal

import httpx

from ..models import Payment
from .base import CreateResult, PaymentError, PaymentProvider, VerifyResult

API = "https://api.stripe.com/v1"


class StripeProvider(PaymentProvider):
    name = "stripe"
    label = "Stripe (carte)"
    currency = "USD"

    def __init__(self, cfg: dict):
        self.key = cfg.get("secret_key") or ""

    def is_configured(self) -> bool:
        return self.key.startswith(("sk_", "rk_"))

    def _client(self) -> httpx.Client:
        return httpx.Client(base_url=API, auth=(self.key, ""), timeout=20)

    def create(self, payment: Payment, return_url: str) -> CreateResult:
        if not self.is_configured():
            raise PaymentError("Stripe non configuré")
        cents = int((Decimal(payment.amount) * 100).to_integral_value())
        sep = "&" if "?" in return_url else "?"
        data = {
            "mode": "payment",
            "client_reference_id": payment.order_id,
            "line_items[0][quantity]": "1",
            "line_items[0][price_data][currency]": payment.currency.lower(),
            "line_items[0][price_data][unit_amount]": str(cents),
            "line_items[0][price_data][product_data][name]": f"Wi-Fi {payment.plan.name}",
            "success_url": f"{return_url}{sep}order={payment.order_id}&session_id={{CHECKOUT_SESSION_ID}}",
            "cancel_url": f"{return_url}{sep}order={payment.order_id}&cancel=1",
            "metadata[order_id]": payment.order_id,
        }
        with self._client() as c:
            r = c.post("/checkout/sessions", data=data, headers={"Idempotency-Key": payment.order_id})
        if r.status_code != 200:
            raise PaymentError(f"Stripe : {r.json().get('error', {}).get('message', r.status_code)}")
        s = r.json()
        return CreateResult(redirect_url=s["url"], provider_reference=s["id"])

    def verify(self, payment: Payment, params: dict) -> VerifyResult:
        sid = payment.provider_reference or params.get("session_id")
        if not sid:
            return VerifyResult(paid=False)
        with self._client() as c:
            r = c.get(f"/checkout/sessions/{sid}")
        if r.status_code != 200:
            return VerifyResult(paid=False, raw={"http": r.status_code})
        s = r.json()
        cents = int((Decimal(payment.amount) * 100).to_integral_value())
        ok = (
            s.get("payment_status") == "paid"
            and s.get("client_reference_id") == payment.order_id
            and int(s.get("amount_total") or 0) >= cents
            and str(s.get("currency", "")).upper() == payment.currency
        )
        email = (s.get("customer_details") or {}).get("email") or ""
        return VerifyResult(paid=ok, provider_reference=sid, payer=email,
                            raw={"id": sid, "payment_status": s.get("payment_status"), "payment_intent": s.get("payment_intent")})

    def is_final_failure(self, payment: Payment, params: dict) -> bool:
        return bool(params.get("cancel"))

    def test(self) -> str:
        if not self.is_configured():
            raise PaymentError("Clé secrète Stripe requise (sk_test_… ou sk_live_…)")
        with self._client() as c:
            r = c.get("/balance")
        if r.status_code != 200:
            raise PaymentError(f"Stripe : {r.json().get('error', {}).get('message', r.status_code)}")
        mode = "test" if self.key.startswith(("sk_test", "rk_test")) else "live"
        return f"Clé Stripe valide (mode {mode})"
