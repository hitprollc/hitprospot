from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import admin_only, staff
from ..models import PromoCode, User
from ..services.audit import audit
from ..services.promos import CODE_RE, normalize, stats

router = APIRouter(prefix="/api/promos", tags=["promos"])


class PromoIn(BaseModel):
    code: str
    percent: int = Field(0, ge=0, le=100)
    amount_htg: Decimal = Field(Decimal("0"), ge=0)
    amount_usd: Decimal = Field(Decimal("0"), ge=0)
    plan_ids: list[int] = []
    renewals: bool = True
    max_uses: int = Field(0, ge=0)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    is_active: bool = True
    note: str = Field("", max_length=255)

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        v = normalize(v)
        if not CODE_RE.match(v):
            raise ValueError("3 à 30 caractères : lettres, chiffres, - ou _")
        return v


def _out(p: PromoCode, st: dict) -> dict:
    return {**{k: getattr(p, k) for k in ("id", "code", "percent", "amount_htg", "amount_usd", "plan_ids", "renewals",
                                         "max_uses", "uses", "starts_at", "ends_at", "is_active", "note", "created_at")},
            **st.get(p.id, {"discount_htg": 0.0, "discount_usd": 0.0, "revenue_htg": 0.0, "revenue_usd": 0.0})}


def _check(data: PromoIn) -> None:
    if not data.percent and not data.amount_htg and not data.amount_usd:
        raise HTTPException(422, "Indiquez un pourcentage ou un montant de rabais")
    if data.starts_at and data.ends_at and data.ends_at <= data.starts_at:
        raise HTTPException(422, "La fin doit être après le début")


@router.get("")
def list_promos(db: Session = Depends(get_db), _: User = Depends(staff)):
    st = stats(db)
    return [_out(p, st) for p in db.execute(select(PromoCode).order_by(PromoCode.id.desc())).scalars()]


@router.post("", status_code=201)
def create_promo(data: PromoIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    _check(data)
    p = PromoCode(**data.model_dump())
    if p.percent:
        p.amount_htg = p.amount_usd = Decimal("0")
    db.add(p)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Ce code existe déjà")
    audit(db, me, "create", "promo", p.id, code=p.code)
    db.commit()
    return _out(p, {})


@router.put("/{promo_id}")
def update_promo(promo_id: int, data: PromoIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    _check(data)
    p = db.get(PromoCode, promo_id)
    if not p:
        raise HTTPException(404)
    for k, v in data.model_dump().items():
        setattr(p, k, v)
    if p.percent:
        p.amount_htg = p.amount_usd = Decimal("0")
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Ce code existe déjà")
    audit(db, me, "update", "promo", p.id)
    db.commit()
    return _out(p, stats(db))


@router.delete("/{promo_id}", status_code=204)
def delete_promo(promo_id: int, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    """Un code déjà utilisé est désactivé (l'historique des paiements le garde), sinon supprimé."""
    p = db.get(PromoCode, promo_id)
    if p:
        if p.uses:
            p.is_active = False
        else:
            db.delete(p)
        audit(db, me, "delete", "promo", promo_id)
        db.commit()
