"""NatCash (Natcom) - point d'intégration.

NatCash ne publie pas d'API marchande publique : l'accès est fourni par Natcom après
signature d'un contrat marchand. Ce module définit le contrat attendu ; il suffit
d'implémenter create()/verify() avec la documentation reçue de Natcom.
"""
from __future__ import annotations

from ..models import Payment
from .base import CreateResult, PaymentError, PaymentProvider, VerifyResult


class NatCashProvider(PaymentProvider):
    name = "natcash"
    label = "NatCash"
    currency = "HTG"

    def __init__(self, cfg: dict):
        self.url, self.key, self.secret = cfg.get("api_url") or "", cfg.get("api_key") or "", cfg.get("secret") or ""

    def is_configured(self) -> bool:
        return bool(self.url and self.key and self.secret)

    def create(self, payment: Payment, return_url: str) -> CreateResult:
        raise PaymentError("NatCash : intégration à compléter avec la documentation marchande Natcom")

    def verify(self, payment: Payment, params: dict) -> VerifyResult:
        raise PaymentError("NatCash : intégration à compléter avec la documentation marchande Natcom")
