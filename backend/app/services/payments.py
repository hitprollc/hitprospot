from __future__ import annotations

import secrets
from decimal import Decimal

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


def fulfill(db: Session, payment: Payment, result: VerifyResult) -> Payment:
    """Idempotent : un paiement payé ne génère qu'un seul code."""
    if payment.status == PaymentStatus.paid:
        return payment
    payment.raw = result.raw or {}
    payment.provider_reference = result.provider_reference
    if not result.paid:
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
