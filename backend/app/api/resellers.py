from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import admin_only, staff
from ..models import Reseller, Sale, User, Voucher, VoucherStatus
from ..schemas import ResellerIn, ResellerOut, SettleIn
from ..services.audit import audit

router = APIRouter(prefix="/api/resellers", tags=["resellers"])


@router.get("")
def list_resellers(db: Session = Depends(get_db), _: User = Depends(staff)):
    out = []
    for r in db.execute(select(Reseller).order_by(Reseller.name)).scalars():
        sold, revenue = db.execute(
            select(func.count(), func.coalesce(func.sum(Sale.amount_htg), 0)).where(Sale.reseller_id == r.id)
        ).one()
        stock = db.execute(
            select(func.count()).select_from(Voucher).where(Voucher.reseller_id == r.id, Voucher.status == VoucherStatus.new)
        ).scalar()
        out.append({**ResellerOut.model_validate(r).model_dump(), "sold": sold, "revenue_htg": float(revenue), "stock": stock})
    return out


@router.post("", response_model=ResellerOut, status_code=201)
def create_reseller(data: ResellerIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    r = Reseller(**data.model_dump())
    db.add(r)
    db.flush()
    audit(db, me, "create", "reseller", r.id, name=r.name)
    db.commit()
    return r


@router.put("/{reseller_id}", response_model=ResellerOut)
def update_reseller(reseller_id: int, data: ResellerIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    r = db.get(Reseller, reseller_id)
    if not r:
        raise HTTPException(404)
    for k, v in data.model_dump().items():
        setattr(r, k, v)
    db.commit()
    return r


@router.post("/{reseller_id}/settle", response_model=ResellerOut)
def settle(reseller_id: int, data: SettleIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    """Le revendeur a reversé un montant : on diminue son solde dû."""
    r = db.get(Reseller, reseller_id)
    if not r:
        raise HTTPException(404)
    r.balance_htg = Decimal(r.balance_htg) - data.amount_htg
    audit(db, me, "settle", "reseller", r.id, amount_htg=str(data.amount_htg), note=data.note)
    db.commit()
    return r


@router.delete("/{reseller_id}", status_code=204)
def delete_reseller(reseller_id: int, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    r = db.get(Reseller, reseller_id)
    if r:
        r.is_active = False
        db.commit()
