"""NatCash (Natcom) - NON OPÉRATIONNEL.

Natcom ne publie aucune documentation d'API marchande officielle : elle est fournie après
signature d'un contrat marchand. Aucun endpoint n'est donc implémenté ici (aucun n'est inventé) ;
le fournisseur est marqué non opérationnel et n'est JAMAIS proposé aux clients, même activé.
Pour le finaliser : implémenter create()/verify() d'après la documentation remise par Natcom,
avec vérification serveur du montant, de la devise et de la référence (voir moncash.py),
puis passer `operational = True` et ajouter les tests correspondants.
"""
from __future__ import annotations

from ..models import Payment
from .base import CreateResult, PaymentError, PaymentProvider, VerifyResult


class NatCashProvider(PaymentProvider):
    name = "natcash"
    label = "NatCash"
    currency = "HTG"
    operational = False

    def __init__(self, cfg: dict):
        self.url, self.key, self.secret = cfg.get("api_url") or "", cfg.get("api_key") or "", cfg.get("secret") or ""

    def is_configured(self) -> bool:
        return bool(self.url and self.key and self.secret)

    def create(self, payment: Payment, return_url: str) -> CreateResult:
        raise PaymentError("NatCash : intégration à compléter avec la documentation marchande Natcom")

    def test(self) -> str:
        raise PaymentError("NatCash n'est pas encore opérationnel : documentation marchande Natcom requise")

    def verify(self, payment: Payment, params: dict) -> VerifyResult:
        raise PaymentError("NatCash : intégration à compléter avec la documentation marchande Natcom")
