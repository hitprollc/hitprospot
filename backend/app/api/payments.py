from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import staff
from ..models import Payment, User
from ..schemas import PaymentOut

router = APIRouter(prefix="/api/payments", tags=["payments"])


@router.get("")
def list_payments(db: Session = Depends(get_db), _: User = Depends(staff), page: int = Query(1, ge=1), size: int = Query(50, le=500)):
    total = db.execute(select(func.count()).select_from(Payment)).scalar()
    rows = db.execute(select(Payment).order_by(Payment.id.desc()).offset((page - 1) * size).limit(size)).scalars().all()
    return {"items": [PaymentOut.model_validate(p) for p in rows], "total": total, "page": page, "size": size}
