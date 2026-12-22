"""Rapports comptables, dépenses et relevés revendeurs."""
from datetime import date, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import admin_only, staff
from ..models import Expense, Reseller, Router, User
from ..services import accounting as acc
from ..services.audit import audit

router = APIRouter(prefix="/api/reports", tags=["reports"])
MAX_DAYS = 400
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def period(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    today = datetime.now(acc.TZ).date()
    end = date_to or today
    start = date_from or end.replace(day=1)
    if start > end:
        raise HTTPException(422, "La date de début doit précéder la date de fin")
    if (end - start).days > MAX_DAYS:
        raise HTTPException(422, f"Période limitée à {MAX_DAYS} jours")
    return start, end


def _file(data: bytes, media: str, name: str) -> Response:
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/summary")
def summary(date_from: date | None = None, date_to: date | None = None, router_id: int | None = None,
            db: Session = Depends(get_db), _: User = Depends(staff)):
    s, e = period(date_from, date_to)
    return acc.report(db, s, e, router_id)


@router.get("/export")
def export(fmt: str = Query("xlsx", pattern="^(xlsx|pdf)$"), date_from: date | None = None, date_to: date | None = None,
           router_id: int | None = None, lang: str = "fr", db: Session = Depends(get_db), me: User = Depends(staff)):
    s, e = period(date_from, date_to)
    r = acc.report(db, s, e, router_id)
    audit(db, me, "report_export", "report", "", fmt=fmt, start=str(s), end=str(e))
    db.commit()
    name = f"hitprospot-rapport-{s}-{e}.{fmt}"
    if fmt == "xlsx":
        return _file(acc.to_xlsx(db, r, lang), XLSX, name)
    return _file(acc.to_pdf(db, r, lang), "application/pdf", name)


@router.get("/resellers/{reseller_id}/statement")
def reseller_statement(reseller_id: int, fmt: str = Query("pdf", pattern="^(pdf|json)$"), date_from: date | None = None,
                       date_to: date | None = None, lang: str = "fr", db: Session = Depends(get_db), _: User = Depends(staff)):
    r = db.get(Reseller, reseller_id)
    if not r:
        raise HTTPException(404)
    s, e = period(date_from, date_to)
    st = acc.statement(db, r, s, e)
    if fmt == "json":
        return st
    return _file(acc.statement_pdf(db, st, lang), "application/pdf", f"releve-{r.id}-{s}-{e}.pdf")


# --- Dépenses -------------------------------------------------------------------------------
class ExpenseIn(BaseModel):
    spent_on: date
    category: str = Field("autre", min_length=1, max_length=40)
    description: str = Field("", max_length=255)
    amount_htg: Decimal = Field(Decimal("0"), ge=0, le=Decimal("100000000"))
    amount_usd: Decimal = Field(Decimal("0"), ge=0, le=Decimal("1000000"))
    router_id: int | None = None


def _expense_out(x: Expense) -> dict:
    return {"id": x.id, "spent_on": x.spent_on, "category": x.category, "description": x.description,
            "amount_htg": x.amount_htg, "amount_usd": x.amount_usd, "router_id": x.router_id}


@router.get("/expenses")
def list_expenses(date_from: date | None = None, date_to: date | None = None, db: Session = Depends(get_db),
                  _: User = Depends(staff)):
    s, e = period(date_from, date_to)
    rows = db.execute(select(Expense).where(Expense.spent_on >= s, Expense.spent_on <= e)
                      .order_by(Expense.spent_on.desc(), Expense.id.desc())).scalars()
    return {"categories": acc.CATEGORIES, "items": [_expense_out(x) for x in rows]}


def _check(db: Session, data: ExpenseIn) -> None:
    if data.amount_htg <= 0 and data.amount_usd <= 0:
        raise HTTPException(422, "Montant requis")
    if data.router_id and not db.get(Router, data.router_id):
        raise HTTPException(422, "Routeur inconnu")
    if data.spent_on > datetime.now(acc.TZ).date() + timedelta(days=366):
        raise HTTPException(422, "Date invalide")


@router.post("/expenses", status_code=201)
def create_expense(data: ExpenseIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    _check(db, data)
    x = Expense(**data.model_dump(), created_by=me.id)
    x.category = x.category.strip().lower()
    db.add(x)
    db.flush()
    audit(db, me, "create", "expense", x.id, amount_htg=str(x.amount_htg), amount_usd=str(x.amount_usd))
    db.commit()
    return _expense_out(x)


@router.put("/expenses/{expense_id}")
def update_expense(expense_id: int, data: ExpenseIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    x = db.get(Expense, expense_id)
    if not x:
        raise HTTPException(404)
    _check(db, data)
    for k, v in data.model_dump().items():
        setattr(x, k, v)
    x.category = x.category.strip().lower()
    audit(db, me, "update", "expense", x.id)
    db.commit()
    return _expense_out(x)


@router.delete("/expenses/{expense_id}", status_code=204)
def delete_expense(expense_id: int, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    x = db.get(Expense, expense_id)
    if x:
        db.delete(x)
        audit(db, me, "delete", "expense", expense_id)
        db.commit()
