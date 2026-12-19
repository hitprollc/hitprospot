"""Digicel MonCash (API "MonCash Button" REST).

Documentation : https://sandbox.moncashbutton.digicelgroup.com/Moncash-business/resources/doc/RestAPI_MonCash_doc.pdf
Configurez l'URL de retour dans le portail marchand MonCash :
  <HPS_PUBLIC_URL>/api/public/payments/moncash/return
À valider avec vos identifiants sandbox avant la mise en production.
"""
from __future__ import annotations

import httpx

from ..models import Payment
from .base import CreateResult, PaymentError, PaymentProvider, VerifyResult

HOSTS = {
    "sandbox": ("https://sandbox.moncashbutton.digicelgroup.com/Api", "https://sandbox.moncashbutton.digicelgroup.com/Moncash-middleware"),
    "live": ("https://moncashbutton.digicelgroup.com/Api", "https://moncashbutton.digicelgroup.com/Moncash-middleware"),
}


class MonCashProvider(PaymentProvider):
    name = "moncash"
    label = "MonCash"
    currency = "HTG"

    def __init__(self, cfg: dict):
        self.client_id, self.secret = cfg.get("client_id") or "", cfg.get("client_secret") or ""
        self.api, self.gateway = HOSTS.get(cfg.get("mode") or "sandbox", HOSTS["sandbox"])

    def is_configured(self) -> bool:
        return bool(self.client_id and self.secret)

    def _token(self, client: httpx.Client) -> str:
        r = client.post(
            f"{self.api}/oauth/token",
            auth=(self.client_id, self.secret),
            data={"scope": "read,write", "grant_type": "client_credentials"},
            headers={"Accept": "application/json"},
        )
        if r.status_code != 200:
            raise PaymentError(f"MonCash token: HTTP {r.status_code}")
        return r.json()["access_token"]

    def create(self, payment: Payment, return_url: str) -> CreateResult:
        if not self.is_configured():
            raise PaymentError("MonCash non configuré")
        if payment.currency != "HTG":
            raise PaymentError("MonCash n'accepte que les HTG")
        with httpx.Client(timeout=20) as c:
            token = self._token(c)
            r = c.post(
                f"{self.api}/v1/CreatePayment",
                json={"amount": float(payment.amount), "orderId": payment.order_id},
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )
            if r.status_code not in (200, 202):
                raise PaymentError(f"MonCash CreatePayment: HTTP {r.status_code} {r.text[:200]}")
            pt = r.json().get("payment_token", {}).get("token")
            if not pt:
                raise PaymentError("MonCash: jeton de paiement absent")
        return CreateResult(redirect_url=f"{self.gateway}/Payment/Redirect?token={pt}")

    def verify(self, payment: Payment, params: dict) -> VerifyResult:
        with httpx.Client(timeout=20) as c:
            token = self._token(c)
            headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
            tx = params.get("transactionId")
            if tx:
                r = c.post(f"{self.api}/v1/RetrieveTransactionPayment", json={"transactionId": tx}, headers=headers)
            else:
                r = c.post(f"{self.api}/v1/RetrieveOrderPayment", json={"orderId": payment.order_id}, headers=headers)
            if r.status_code != 200:
                return VerifyResult(paid=False, raw={"http": r.status_code})
            data = r.json()
        p = data.get("payment") or {}
        ok = str(p.get("message", "")).lower() == "successful" and str(p.get("reference")) == payment.order_id
        ok = ok and float(p.get("cost", 0)) >= float(payment.amount)
        return VerifyResult(paid=ok, provider_reference=str(p.get("transaction_id", "")), payer=str(p.get("payer", "")), raw=data)

    def test(self) -> str:
        """Vérifie les identifiants en demandant un jeton d'accès."""
        if not self.is_configured():
            raise PaymentError("Client ID et Client Secret requis")
        with httpx.Client(timeout=20) as c:
            self._token(c)
        return "Jeton MonCash obtenu : identifiants valides"

    def order_from_params(self, params: dict) -> str | None:
        if params.get("orderId") or params.get("order"):
            return params.get("orderId") or params.get("order")
        tx = params.get("transactionId")
        if not tx or not self.is_configured():
            return None
        with httpx.Client(timeout=20) as c:
            token = self._token(c)
            r = c.post(f"{self.api}/v1/RetrieveTransactionPayment", json={"transactionId": tx},
                       headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
            if r.status_code != 200:
                return None
            return str((r.json().get("payment") or {}).get("reference") or "") or None
