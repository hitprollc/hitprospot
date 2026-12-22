"""Zelle : pas d'API marchand publique, donc paiement MANUEL.

Le client envoie le montant par Zelle au destinataire configuré avec la référence de commande,
puis indique son nom / numéro de confirmation. Un administrateur vérifie la réception dans son
application bancaire et valide le paiement (menu Paiements) : le code Wi-Fi est alors créé et
affiché au client.
"""
from __future__ import annotations

from ..models import Payment
from .base import CreateResult, PaymentError, PaymentProvider, VerifyResult


class ZelleProvider(PaymentProvider):
    name = "zelle"
    label = "Zelle"
    currency = "USD"
    manual = True

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def is_configured(self) -> bool:
        return bool(self.cfg.get("recipient"))

    def create(self, payment: Payment, return_url: str) -> CreateResult:
        if not self.is_configured():
            raise PaymentError("Zelle non configuré")
        return CreateResult(redirect_url=f"/buy/manual/{payment.order_id}?t={payment.access_token}")

    def verify(self, payment: Payment, params: dict) -> VerifyResult:
        # La validation se fait uniquement par un administrateur (voir api/payments.py).
        return VerifyResult(paid=False)

    def test(self) -> str:
        if not self.is_configured():
            raise PaymentError("Destinataire Zelle (e-mail ou téléphone) requis")
        return f"Paiements Zelle vers {self.cfg['recipient']}"
