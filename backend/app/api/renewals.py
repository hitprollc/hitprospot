from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import any_user, staff
from ..models import Plan, Renewal, Role, User, Voucher
from ..schemas import RenewalOut
from ..services.audit import audit
from ..services.renewals import RenewalError, apply_now, create_renewal, retry

router = APIRouter(prefix="/api/renewals", tags=["renewals"])


class RenewIn(BaseModel):
    plan_id: int
    record_sale: bool = True  # False : geste commercial (aucune vente enregistrée)
    note: str = Field(default="", max_length=255)


def out(db: Session, ren: Renewal) -> RenewalOut:
    v = db.get(Voucher, ren.voucher_id)
    plan = db.get(Plan, ren.plan_id)
    return RenewalOut.model_validate(ren).model_copy(update={"code": v.code if v else "", "plan_name": plan.name if plan else ""})


@router.get("")
def list_renewals(db: Session = Depends(get_db), user: User = Depends(any_user), voucher_id: int | None = None,
                  status: str | None = None, page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=500)):
    q = select(Renewal)
    if user.role == Role.reseller:
        q = q.where(Renewal.reseller_id == (user.reseller_id or -1))
    if voucher_id:
        q = q.where(Renewal.voucher_id == voucher_id)
    if status:
        q = q.where(Renewal.status == status)
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar()
    rows = db.execute(q.order_by(Renewal.id.desc()).offset((page - 1) * size).limit(size)).scalars().all()
    return {"items": [out(db, r) for r in rows], "total": total}


@router.post("/voucher/{voucher_id}", status_code=201)
def renew_voucher(voucher_id: int, data: RenewIn, db: Session = Depends(get_db), me: User = Depends(staff)):
    """Renouvellement manuel (comptoir, paiement reçu hors ligne, geste commercial)."""
    v = db.get(Voucher, voucher_id)
    plan = db.get(Plan, data.plan_id)
    if not v:
        raise HTTPException(404, "Code introuvable")
    try:
        ren = create_renewal(db, v, plan, channel="manual" if data.record_sale else "gift", user=me,
                             record_sale=data.record_sale, note=data.note)
    except (RenewalError, ValueError) as e:
        db.rollback()
        raise HTTPException(400, str(e))
    audit(db, me, "renew", "voucher", v.id, code=v.code, plan=plan.code, sale=data.record_sale)
    db.commit()
    return out(db, apply_now(db, ren))


@router.post("/{renewal_id}/retry")
def retry_renewal(renewal_id: int, db: Session = Depends(get_db), me: User = Depends(staff)):
    ren = db.get(Renewal, renewal_id)
    if not ren:
        raise HTTPException(404)
    return out(db, retry(db, ren))
