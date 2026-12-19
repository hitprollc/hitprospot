from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import admin_only, staff
from ..models import Plan, User, Voucher
from ..schemas import PlanIn, PlanOut
from ..services.audit import audit
from ..services.vouchers import sync_plan_everywhere

router = APIRouter(prefix="/api/plans", tags=["plans"])


@router.get("", response_model=list[PlanOut])
def list_plans(db: Session = Depends(get_db), _: User = Depends(staff)):
    return db.execute(select(Plan).order_by(Plan.sort_order, Plan.price_htg)).scalars().all()


@router.post("", status_code=201)
def create_plan(data: PlanIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    p = Plan(**data.model_dump())
    db.add(p)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Ce code de forfait existe déjà")
    audit(db, me, "create", "plan", p.id, code=p.code)
    db.commit()
    sync = sync_plan_everywhere(db, p) if p.is_active else {}
    return {"plan": PlanOut.model_validate(p), "sync": sync}


@router.put("/{plan_id}")
def update_plan(plan_id: int, data: PlanIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    p = db.get(Plan, plan_id)
    if not p:
        raise HTTPException(404)
    if data.code != p.code:
        raise HTTPException(400, "Le code d'un forfait ne peut pas changer (il nomme le profil MikroTik)")
    for k, v in data.model_dump().items():
        setattr(p, k, v)
    audit(db, me, "update", "plan", p.id)
    db.commit()
    return {"plan": PlanOut.model_validate(p), "sync": sync_plan_everywhere(db, p)}


@router.delete("/{plan_id}", status_code=204)
def delete_plan(plan_id: int, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    p = db.get(Plan, plan_id)
    if not p:
        return
    used = db.execute(select(func.count()).select_from(Voucher).where(Voucher.plan_id == plan_id)).scalar()
    if used:
        p.is_active = False  # on archive au lieu de supprimer (historique des ventes)
    else:
        db.delete(p)
    audit(db, me, "delete", "plan", plan_id)
    db.commit()
