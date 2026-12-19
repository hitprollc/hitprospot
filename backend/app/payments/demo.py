"""Fournisseur de démonstration : simule un paiement réussi (pour tester le flux complet)."""
from ..config import get_settings
from ..models import Payment
from .base import CreateResult, PaymentProvider, VerifyResult


class DemoProvider(PaymentProvider):
    name = "demo"

    def is_configured(self) -> bool:
        return True

    def create(self, payment: Payment, return_url: str) -> CreateResult:
        return CreateResult(redirect_url=f"{get_settings().public_url}/buy/demo-pay?order={payment.order_id}")

    def verify(self, payment: Payment, params: dict) -> VerifyResult:
        return VerifyResult(paid=params.get("result") == "success", provider_reference="DEMO-" + payment.order_id)
