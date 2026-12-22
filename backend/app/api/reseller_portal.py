"""Espace revendeur : tableau de bord, portefeuille, génération et vente de codes selon ses permissions."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_roles
from ..models import Plan, Reseller, Role, Router, Sale, User, Voucher, VoucherStatus
from ..schemas import BatchOut, ResellerBatchIn, ResellerOut, ResellerRenewIn, ResellerSellIn, VoucherOut
from ..services import resellers as svc
from ..services.audit import audit
from ..services.sync import record_sale
from ..services.vouchers import generate_batch
from .resellers import tx_page

router = APIRouter(prefix="/api/reseller", tags=["reseller-portal"])
TZ = ZoneInfo("America/Port-au-Prince")
reseller_user = require_roles(Role.reseller)


def _me(db: Session, user: User) -> Reseller:
    r = db.get(Reseller, user.reseller_id) if user.reseller_id else None
    if not r or not r.is_active:
        raise HTTPException(403, "Compte revendeur inactif")
    return r


def _check(db: Session, r: Reseller, plan_id: int, router_id: int, perm: str) -> tuple[Plan, Router]:
    perms = svc.permissions(r)
    if not perms.get(perm):
        raise HTTPException(403, "Action non autorisée pour ce revendeur")
    plan, rtr = db.get(Plan, plan_id), db.get(Router, router_id)
    if not plan or not svc.allowed_plan(r, plan):
        raise HTTPException(403, "Forfait non autorisé")
    if not rtr or not svc.allowed_router(r, rtr):
        raise HTTPException(403, "Routeur non autorisé")
    return plan, rtr


@router.get("/me")
def me(db: Session = Depends(get_db), user: User = Depends(reseller_user)):
    r = _me(db, user)
    now = datetime.now(TZ)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

    def totals(since):
        c, h, com = db.execute(select(func.count(), func.coalesce(func.sum(Sale.amount_htg), 0),
                                      func.coalesce(func.sum(Sale.commission_htg), 0))
                               .where(Sale.reseller_id == r.id, Sale.created_at >= since)).one()
        return {"count": c, "htg": float(h), "commission_htg": float(com)}

    stock = dict(db.execute(select(Voucher.plan_id, func.count()).where(
        Voucher.reseller_id == r.id, Voucher.status == VoucherStatus.new).group_by(Voucher.plan_id)).all())
    plans = [p for p in db.execute(select(Plan).order_by(Plan.sort_order, Plan.id)).scalars() if svc.allowed_plan(r, p)]
    routers = [x for x in db.execute(select(Router).order_by(Router.name)).scalars() if svc.allowed_router(r, x)]
    return {
        "reseller": ResellerOut.model_validate(r).model_dump(),
        "permissions": svc.permissions(r),
        "available_htg": float(r.wallet_htg + r.credit_limit_htg) if r.billing_mode == "prepaid" else None,
        "today": totals(today),
        "week": totals(today - timedelta(days=6)),
        "month": totals(month),
        "plans": [{"id": p.id, "name": p.name, "color": p.color, "price_htg": float(p.price_htg),
                   "price_usd": float(p.price_usd), "commission_percent": float(svc.commission_percent(r, p.id)),
                   "unit_cost_htg": float(svc.unit_cost(r, p)), "stock": stock.get(p.id, 0)} for p in plans],
        "routers": [{"id": x.id, "name": x.name, "online": x.online} for x in routers],
    }


@router.get("/transactions")
def transactions(db: Session = Depends(get_db), user: User = Depends(reseller_user),
                 page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200)):
    return tx_page(db, _me(db, user).id, page, size)


@router.post("/batches", status_code=201)
def create_batch(data: ResellerBatchIn, db: Session = Depends(get_db), user: User = Depends(reseller_user)):
    r = _me(db, user)
    plan, rtr = _check(db, r, data.plan_id, data.router_id, "generate")
    if data.quantity > int(svc.permissions(r)["max_batch"]):
        raise HTTPException(403, f"Quantité maximale autorisée : {svc.permissions(r)['max_batch']}")
    try:
        batch, _, errors = generate_batch(db, plan=plan, router=rtr, quantity=data.quantity, created_by=user,
                                          reseller=r, note=data.note)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit(db, user, "generate", "batch", batch.id, quantity=data.quantity, plan=plan.code, router=rtr.name, reseller=r.id)
    db.commit()
    return {"batch": BatchOut.model_validate(batch), "errors": errors[:50]}


@router.post("/sell", status_code=201)
def sell(data: ResellerSellIn, db: Session = Depends(get_db), user: User = Depends(reseller_user)):
    """Vente au comptoir : prend un code en stock (ou en crée un) et enregistre la vente."""
    r = _me(db, user)
    plan, rtr = _check(db, r, data.plan_id, data.router_id, "sell")
    v = db.execute(select(Voucher).where(
        Voucher.reseller_id == r.id, Voucher.plan_id == plan.id, Voucher.router_id == rtr.id,
        Voucher.status == VoucherStatus.new, Voucher.pushed.is_(True),
        ~select(Sale.id).where(Sale.voucher_id == Voucher.id).exists(),
    ).order_by(Voucher.id).limit(1).with_for_update(skip_locked=True)).scalar_one_or_none()
    errors: list[str] = []
    if v is None:
        try:
            _, vouchers, errors = generate_batch(db, plan=plan, router=rtr, quantity=1, created_by=user, reseller=r,
                                                 note="vente au comptoir")
        except ValueError as e:
            raise HTTPException(400, str(e))
        v = vouchers[0]
        if not v.pushed:
            raise HTTPException(502, f"Code créé mais non envoyé au routeur : {'; '.join(errors) or 'routeur injoignable'}")
    record_sale(db, v, channel="reseller")
    audit(db, user, "sell", "voucher", v.id, code=v.code, reseller=r.id)
    db.commit()
    return VoucherOut.model_validate(v)


@router.post("/renew", status_code=201)
def renew(data: ResellerRenewIn, db: Session = Depends(get_db), user: User = Depends(reseller_user)):
    """Renouvelle le code d'un client (il garde son code). Débite le portefeuille ou augmente le solde dû."""
    from ..services.renewals import RenewalError, apply_now, create_renewal
    from .renewals import out

    r = _me(db, user)
    if not svc.permissions(r).get("renew"):
        raise HTTPException(403, "Action non autorisée pour ce revendeur")
    code = data.code.strip()
    q = select(Voucher).where(Voucher.code == code)
    if data.router_id:
        q = q.where(Voucher.router_id == data.router_id)
    found = [v for v in db.execute(q).scalars() if svc.allowed_router(r, db.get(Router, v.router_id))]
    if not found:
        raise HTTPException(404, "Code introuvable")
    if len(found) > 1:
        raise HTTPException(409, "Ce code existe sur plusieurs routeurs : choisissez le routeur")
    v = found[0]
    plan = db.get(Plan, data.plan_id)
    if not plan or not svc.allowed_plan(r, plan):
        raise HTTPException(403, "Forfait non autorisé")
    try:
        ren = create_renewal(db, v, plan, channel="reseller", user=user, reseller=r)
    except (RenewalError, ValueError) as e:
        db.rollback()
        raise HTTPException(400, str(e))
    audit(db, user, "renew", "voucher", v.id, code=v.code, plan=plan.code, reseller=r.id)
    db.commit()
    return out(db, apply_now(db, ren))


@router.get("/statement")
def my_statement(date_from: date | None = None, date_to: date | None = None, lang: str = "fr",
                 db: Session = Depends(get_db), user: User = Depends(reseller_user)):
    """Relevé de compte PDF du revendeur connecté."""
    from fastapi.responses import Response

    from ..services import accounting as acc
    from .reports import period

    r = _me(db, user)
    s, e = period(date_from, date_to)
    pdf = acc.statement_pdf(db, acc.statement(db, r, s, e), lang)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="releve-{s}-{e}.pdf"'})
