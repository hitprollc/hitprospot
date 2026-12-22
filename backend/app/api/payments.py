from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import staff
from ..deps import admin_only
from ..models import Payment, PaymentEvent, PaymentStatus, User
from ..payments.base import PaymentError, VerifyResult
from ..payments.registry import get_provider
from ..schemas import PaymentOut
from ..services.audit import audit
from ..services.payments import fulfill, log_event, reconcile, reconciliation_report

router = APIRouter(prefix="/api/payments", tags=["payments"])


def _out(p: Payment) -> dict:
    raw = p.raw or {}
    return {**PaymentOut.model_validate(p).model_dump(), "payer_name": raw.get("payer_name", ""),
            "confirmation": raw.get("confirmation", ""), "declared": bool(raw.get("declared"))}


@router.get("")
def list_payments(db: Session = Depends(get_db), _: User = Depends(staff), status: PaymentStatus | None = None,
                  page: int = Query(1, ge=1), size: int = Query(50, le=500)):
    stmt = select(Payment)
    if status:
        stmt = stmt.where(Payment.status == status)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar()
    rows = db.execute(stmt.order_by(Payment.id.desc()).offset((page - 1) * size).limit(size)).scalars().all()
    return {"items": [_out(p) for p in rows], "total": total, "page": page, "size": size}


@router.get("/reconciliation")
def reconciliation(db: Session = Depends(get_db), _: User = Depends(staff)):
    """Anomalies : payé sans code, code non poussé, attente prolongée, erreurs récentes."""
    return reconciliation_report(db)


@router.post("/reconcile")
def reconcile_now(db: Session = Depends(get_db), me: User = Depends(admin_only)):
    out = reconcile(db)
    audit(db, me, "payments_reconcile", "payment", "", **out)
    db.commit()
    return {**out, "report": reconciliation_report(db)}


@router.get("/{payment_id}/events")
def events(payment_id: int, db: Session = Depends(get_db), _: User = Depends(staff)):
    rows = db.execute(select(PaymentEvent).where(PaymentEvent.payment_id == payment_id).order_by(PaymentEvent.id)).scalars()
    return [{"event": e.event, "detail": e.detail, "created_at": e.created_at} for e in rows]


def _pending(db: Session, payment_id: int) -> Payment:
    p = db.get(Payment, payment_id)
    if not p:
        raise HTTPException(404)
    if p.status != PaymentStatus.pending:
        raise HTTPException(409, "Ce paiement n'est plus en attente")
    return p


@router.post("/{payment_id}/approve")
def approve(payment_id: int, data: dict = Body(default={}), db: Session = Depends(get_db), me: User = Depends(staff)):
    """Validation manuelle (Zelle) : l'équipe a vérifié la réception de l'argent."""
    p = _pending(db, payment_id)
    prov = get_provider(p.provider, db)
    if not prov or not prov.manual:
        raise HTTPException(400, "Seuls les paiements manuels (Zelle) se valident à la main ; utilisez « Vérifier »")
    ref = str(data.get("reference") or (p.raw or {}).get("confirmation") or "")[:120]
    fulfill(db, p, VerifyResult(paid=True, provider_reference=ref, raw={"approved_by": me.email}))
    audit(db, me, "payment_approve", "payment", p.id, order=p.order_id)
    db.commit()
    return _out(p)


@router.post("/{payment_id}/reject")
def reject(payment_id: int, db: Session = Depends(get_db), me: User = Depends(staff)):
    p = _pending(db, payment_id)
    p.status = PaymentStatus.failed
    log_event(db, p.id, "rejected", by=me.email)
    audit(db, me, "payment_reject", "payment", p.id, order=p.order_id)
    db.commit()
    return _out(p)


@router.post("/{payment_id}/check")
def check(payment_id: int, db: Session = Depends(get_db), _: User = Depends(staff)):
    """Interroge à nouveau le fournisseur (paiement automatique resté en attente)."""
    p = _pending(db, payment_id)
    prov = get_provider(p.provider, db)
    if not prov or prov.manual:
        raise HTTPException(400, "Vérification automatique impossible pour ce fournisseur")
    try:
        fulfill(db, p, prov.verify(p, {}), keep_pending=True)
    except PaymentError as e:
        raise HTTPException(502, str(e))
    except Exception as e:
        raise HTTPException(502, f"Fournisseur injoignable : {e}")
    return _out(p)
