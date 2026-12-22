from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import admin_only, staff
from ..models import Reseller, ResellerTransaction, Sale, User, Voucher, VoucherStatus
from ..schemas import AdjustIn, ResellerIn, ResellerOut, ResellerTxOut, SettleIn
from ..services import resellers as svc
from ..services.audit import audit

router = APIRouter(prefix="/api/resellers", tags=["resellers"])


def _get(db: Session, reseller_id: int) -> Reseller:
    r = db.get(Reseller, reseller_id)
    if not r:
        raise HTTPException(404, "Revendeur introuvable")
    return r


def _dump(data: ResellerIn) -> dict:
    d = data.model_dump()
    d["plan_commissions"] = {k: str(v) for k, v in data.plan_commissions.items()}
    return d


@router.get("")
def list_resellers(db: Session = Depends(get_db), _: User = Depends(staff)):
    out = []
    for r in db.execute(select(Reseller).order_by(Reseller.name)).scalars():
        sold, revenue, commission = db.execute(
            select(func.count(), func.coalesce(func.sum(Sale.amount_htg), 0), func.coalesce(func.sum(Sale.commission_htg), 0))
            .where(Sale.reseller_id == r.id)
        ).one()
        stock = db.execute(
            select(func.count()).select_from(Voucher).where(Voucher.reseller_id == r.id, Voucher.status == VoucherStatus.new)
        ).scalar()
        accounts = db.execute(select(func.count()).select_from(User).where(User.reseller_id == r.id)).scalar()
        out.append({**ResellerOut.model_validate(r).model_dump(), "sold": sold, "revenue_htg": float(revenue),
                    "commission_htg": float(commission), "stock": stock, "accounts": accounts})
    return out


@router.post("", response_model=ResellerOut, status_code=201)
def create_reseller(data: ResellerIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    r = Reseller(**_dump(data))
    db.add(r)
    db.flush()
    audit(db, me, "create", "reseller", r.id, name=r.name)
    db.commit()
    return r


@router.put("/{reseller_id}", response_model=ResellerOut)
def update_reseller(reseller_id: int, data: ResellerIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    r = _get(db, reseller_id)
    before = {"billing_mode": r.billing_mode, "commission_percent": str(r.commission_percent)}
    for k, v in _dump(data).items():
        setattr(r, k, v)
    audit(db, me, "update", "reseller", r.id, before=before, billing_mode=r.billing_mode,
          commission_percent=str(r.commission_percent))
    db.commit()
    return r


@router.post("/{reseller_id}/settle", response_model=ResellerOut)
def settle(reseller_id: int, data: SettleIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    """Le revendeur a reversé un montant : on diminue son solde dû."""
    _get(db, reseller_id)
    r = svc.settle(db, reseller_id, data.amount_htg, me, data.note)
    audit(db, me, "settle", "reseller", r.id, amount_htg=str(data.amount_htg), note=data.note)
    db.commit()
    return r


@router.post("/{reseller_id}/topup", response_model=ResellerOut)
def topup(reseller_id: int, data: SettleIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    """Recharge du portefeuille prépayé (le revendeur a versé de l'argent d'avance)."""
    _get(db, reseller_id)
    r = svc.topup(db, reseller_id, data.amount_htg, me, data.note)
    audit(db, me, "topup", "reseller", r.id, amount_htg=str(data.amount_htg), note=data.note)
    db.commit()
    return r


@router.post("/{reseller_id}/adjust", response_model=ResellerOut)
def adjust(reseller_id: int, data: AdjustIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    """Correction manuelle (motif obligatoire, tracée)."""
    if data.amount_htg == 0:
        raise HTTPException(400, "Montant nul")
    _get(db, reseller_id)
    r = svc.adjust(db, reseller_id, data.account, data.amount_htg, me, data.note)
    audit(db, me, "adjust", "reseller", r.id, account=data.account, amount_htg=str(data.amount_htg), note=data.note)
    db.commit()
    return r


@router.get("/{reseller_id}/transactions")
def transactions(reseller_id: int, db: Session = Depends(get_db), _: User = Depends(staff),
                 page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=500)):
    _get(db, reseller_id)
    return tx_page(db, reseller_id, page, size)


def tx_page(db: Session, reseller_id: int, page: int, size: int) -> dict:
    q = select(ResellerTransaction).where(ResellerTransaction.reseller_id == reseller_id)
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar()
    rows = db.execute(q.order_by(ResellerTransaction.id.desc()).offset((page - 1) * size).limit(size)).scalars()
    return {"items": [ResellerTxOut.model_validate(t) for t in rows], "total": total, "page": page, "size": size}


@router.delete("/{reseller_id}", status_code=204)
def delete_reseller(reseller_id: int, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    r = db.get(Reseller, reseller_id)
    if r:
        r.is_active = False
        audit(db, me, "disable", "reseller", r.id, name=r.name)
        db.commit()


