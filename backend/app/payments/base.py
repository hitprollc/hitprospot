"""Couche de paiement : chaque fournisseur implémente create() et verify().

Flux : portail /buy -> create() -> redirection vers le fournisseur -> retour sur
/api/public/payments/<provider>/return -> verify() -> fulfill() crée le code, le pousse
sur le routeur, enregistre la vente et affiche le code au client.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from ..models import Payment


class PaymentError(Exception):
    pass


@dataclass
class CreateResult:
    redirect_url: str
    provider_reference: str = ""


@dataclass
class VerifyResult:
    paid: bool
    provider_reference: str = ""
    payer: str = ""
    raw: dict | None = None


class PaymentProvider(ABC):
    name: str = ""
    label: str = ""
    currency: str = "USD"  # devise encaissée par ce fournisseur
    manual: bool = False  # True : paiement validé à la main par un administrateur (Zelle)
    # False : intégration non finalisée (pas de documentation officielle) -> jamais proposée aux clients
    operational: bool = True

    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    def create(self, payment: Payment, return_url: str) -> CreateResult: ...

    @abstractmethod
    def verify(self, payment: Payment, params: dict) -> VerifyResult: ...

    def is_final_failure(self, payment: Payment, params: dict) -> bool:
        """True si le retour indique un abandon définitif (le client a annulé)."""
        return False

    def test(self) -> str:
        """Teste la connexion au fournisseur (identifiants)."""
        raise PaymentError("Test non disponible pour ce fournisseur")

    def order_from_params(self, params: dict) -> str | None:
        """Retrouve l'identifiant de commande à partir des paramètres de retour."""
        return params.get("order") or params.get("orderId")
