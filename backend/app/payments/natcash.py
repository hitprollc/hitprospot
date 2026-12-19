"""NatCash (Natcom) - point d'intégration.

NatCash ne publie pas d'API marchande publique : l'accès est fourni par Natcom après
signature d'un contrat marchand. Ce module définit le contrat attendu ; il suffit
d'implémenter create()/verify() avec la documentation reçue de Natcom.
"""
from __future__ import annotations

from ..config import get_settings
from ..models import Payment
from .base import CreateResult, PaymentError, PaymentProvider, VerifyResult


class NatCashProvider(PaymentProvider):
    name = "natcash"

    def __init__(self):
        s = get_settings()
        self.url, self.key, self.secret = s.natcash_api_url, s.natcash_api_key, s.natcash_secret

    def is_configured(self) -> bool:
        return bool(self.url and self.key and self.secret)

    def create(self, payment: Payment, return_url: str) -> CreateResult:
        raise PaymentError("NatCash : intégration à compléter avec la documentation marchande Natcom")

    def verify(self, payment: Payment, params: dict) -> VerifyResult:
        raise PaymentError("NatCash : intégration à compléter avec la documentation marchande Natcom")
