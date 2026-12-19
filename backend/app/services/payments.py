from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Payment, PaymentStatus, Plan, Router, utcnow
from ..payments.base import VerifyResult
from .sync import record_sale
from .vouchers import generate_batch


def new_order_id() -> str:
    return "HPS" + utcnow().strftime("%y%m%d") + secrets.token_hex(4).upper()


def create_payment(db: Session, provider: str, plan: Plan, router: Router, currency: str, phone: str = "") -> Payment:
    amount = Decimal(plan.price_htg if currency == "HTG" else plan.price_usd)
    p = Payment(
        provider=provider,
        order_id=new_order_id(),
        amount=amount,
        currency=currency,
        plan_id=plan.id,
        router_id=router.id,
        payer_phone=phone,
    )
    db.add(p)
    db.commit()
    return p


def fulfill(db: Session, payment: Payment, result: VerifyResult, keep_pending: bool = False) -> Payment:
    """Idempotent : un paiement payé ne génère qu'un seul code.

    keep_pending=True : un résultat « non payé » laisse la commande en attente (le client peut
    encore payer, ou la confirmation du fournisseur arrive plus tard) au lieu de l'échouer.
    """
    if payment.status == PaymentStatus.paid:
        return payment
    if result.raw:
        payment.raw = {**(payment.raw or {}), **result.raw}
    if result.provider_reference:
        payment.provider_reference = result.provider_reference
    if result.payer and not payment.payer_phone:
        payment.payer_phone = result.payer[:40]
    if not result.paid:
        if not keep_pending:
            payment.status = PaymentStatus.failed
        db.commit()
        return payment
    payment.status = PaymentStatus.paid
    payment.completed_at = utcnow()
    db.commit()
    _, vouchers, _ = generate_batch(
        db,
        plan=payment.plan,
        router=payment.router,
        quantity=1,
        created_by=None,
        code_length=8,
        charset="digits",
        note=f"Paiement {payment.provider} {payment.order_id}",
    )
    v = vouchers[0]
    payment.voucher_id = v.id
    record_sale(db, v, channel=payment.provider, payment_id=payment.id)
    db.commit()
    return payment


AUTO_CHECK_WINDOW = timedelta(hours=2)
AUTO_CHECK_EVERY = timedelta(minutes=2)


def check_pending(db: Session) -> int:
    """Revérifie les paiements automatiques en attente (client qui a fermé la page avant le retour)."""
    from ..payments.registry import get_provider

    now = utcnow()
    paid = 0
    rows = db.execute(select(Payment).where(Payment.status == PaymentStatus.pending,
                                            Payment.created_at >= now - AUTO_CHECK_WINDOW)).scalars().all()
    for p in rows:
        prov = get_provider(p.provider, db)
        if not prov or prov.manual or p.provider == "demo" or not prov.is_configured():
            continue
        if not p.provider_reference and p.provider != "moncash":
            continue
        last = (p.raw or {}).get("last_check")
        if last and now - datetime.fromisoformat(last) < AUTO_CHECK_EVERY:
            continue
        p.raw = {**(p.raw or {}), "last_check": now.isoformat()}
        db.commit()
        try:
            fulfill(db, p, prov.verify(p, {}), keep_pending=True)
            paid += p.status == PaymentStatus.paid
        except Exception:  # réseau / fournisseur indisponible : on réessaiera
            db.rollback()
    # après 24 h, une commande automatique jamais payée est abandonnée
    for p in db.execute(select(Payment).where(Payment.status == PaymentStatus.pending,
                                              Payment.created_at < now - timedelta(hours=24))).scalars():
        prov = get_provider(p.provider, db)
        if prov and not prov.manual:
            p.status = PaymentStatus.cancelled
    db.commit()
    return paid
