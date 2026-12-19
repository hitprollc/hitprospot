from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import any_user
from ..models import Role, Sale, User
from ..schemas import SaleOut

router = APIRouter(prefix="/api/sales", tags=["sales"])


@router.get("")
def list_sales(
    db: Session = Depends(get_db),
    user: User = Depends(any_user),
    router_id: int | None = None,
    reseller_id: int | None = None,
    channel: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=500),
):
    stmt = select(Sale)
    if user.role == Role.reseller:
        reseller_id = user.reseller_id or -1
    for col, val in ((Sale.router_id, router_id), (Sale.reseller_id, reseller_id), (Sale.channel, channel)):
        if val is not None:
            stmt = stmt.where(col == val)
    if date_from:
        stmt = stmt.where(Sale.created_at >= date_from)
    if date_to:
        stmt = stmt.where(Sale.created_at < date_to)
    sub = stmt.subquery()
    totals = db.execute(
        select(func.count(), func.coalesce(func.sum(sub.c.amount_htg), 0), func.coalesce(func.sum(sub.c.amount_usd), 0),
               func.coalesce(func.sum(sub.c.commission_htg), 0))
    ).one()
    rows = db.execute(stmt.order_by(Sale.id.desc()).offset((page - 1) * size).limit(size)).scalars().all()
    return {
        "items": [SaleOut.model_validate(s) for s in rows],
        "total": totals[0],
        "sum_htg": float(totals[1]),
        "sum_usd": float(totals[2]),
        "sum_commission_htg": float(totals[3]),
        "page": page,
        "size": size,
    }
