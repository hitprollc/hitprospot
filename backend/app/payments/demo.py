"""Fournisseur de démonstration : simule un paiement réussi (pour tester le flux complet)."""
from ..models import Payment
from .base import CreateResult, PaymentProvider, VerifyResult


class DemoProvider(PaymentProvider):
    name = "demo"
    label = "Démo (test)"
    currency = "HTG"

    def __init__(self, cfg: dict):
        self.public_url = (cfg.get("public_url") or "").rstrip("/")

    def is_configured(self) -> bool:
        return True

    def create(self, payment: Payment, return_url: str) -> CreateResult:
        return CreateResult(redirect_url=f"{self.public_url}/buy/demo-pay?order={payment.order_id}&t={payment.access_token}")

    def verify(self, payment: Payment, params: dict) -> VerifyResult:
        return VerifyResult(paid=params.get("result") == "success", provider_reference="DEMO-" + payment.order_id)

    def is_final_failure(self, payment: Payment, params: dict) -> bool:
        return params.get("result") == "fail"

    def test(self) -> str:
        return "OK"
