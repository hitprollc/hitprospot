import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import any_user, staff
from ..mikrotik.base import RouterError
from ..mikrotik.factory import get_driver
from ..models import Plan, Reseller, Role, Router, User, Voucher, VoucherBatch, VoucherStatus
from ..schemas import BatchIn, BatchOut, BatchResult, VoucherOut
from ..services.audit import audit
from ..services.sync import record_sale
from ..services.resellers import refund_unused
from ..services.vouchers import generate_batch, push_vouchers

router = APIRouter(prefix="/api/vouchers", tags=["vouchers"])


def _scope(q, user: User):
    """Un revendeur ne voit que ses propres codes."""
    if user.role == Role.reseller:
        return q.where(Voucher.reseller_id == (user.reseller_id or -1))
    return q


@router.get("")
def list_vouchers(
    db: Session = Depends(get_db),
    user: User = Depends(any_user),
    status: VoucherStatus | None = None,
    router_id: int | None = None,
    plan_id: int | None = None,
    batch_id: int | None = None,
    reseller_id: int | None = None,
    q: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=2000),
):
    stmt = _scope(select(Voucher), user)
    for col, val in ((Voucher.status, status), (Voucher.router_id, router_id), (Voucher.plan_id, plan_id),
                     (Voucher.batch_id, batch_id), (Voucher.reseller_id, reseller_id)):
        if val is not None:
            stmt = stmt.where(col == val)
    if q:
        stmt = stmt.where(or_(Voucher.code.ilike(f"%{q}%"), Voucher.last_mac.ilike(f"%{q}%")))
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar()
    rows = db.execute(stmt.order_by(Voucher.id.desc()).offset((page - 1) * size).limit(size)).scalars().all()
    return {"items": [VoucherOut.model_validate(v) for v in rows], "total": total, "page": page, "size": size}


@router.get("/batches", response_model=list[BatchOut])
def list_batches(db: Session = Depends(get_db), user: User = Depends(any_user), limit: int = 100):
    stmt = select(VoucherBatch)
    if user.role == Role.reseller:
        stmt = stmt.where(VoucherBatch.reseller_id == (user.reseller_id or -1))
    return db.execute(stmt.order_by(VoucherBatch.id.desc()).limit(limit)).scalars().all()


@router.post("/batches", response_model=BatchResult, status_code=201)
def create_batch(data: BatchIn, db: Session = Depends(get_db), me: User = Depends(staff)):
    plan = db.get(Plan, data.plan_id)
    rtr = db.get(Router, data.router_id)
    if not plan or not plan.is_active:
        raise HTTPException(400, "Forfait invalide ou inactif")
    if not rtr:
        raise HTTPException(400, "Routeur invalide")
    reseller = db.get(Reseller, data.reseller_id) if data.reseller_id else None
    try:
        batch, _, errors = generate_batch(
            db, plan=plan, router=rtr, quantity=data.quantity, created_by=me, reseller=reseller,
            prefix=data.prefix, code_length=data.code_length, charset=data.charset,
            same_password=data.same_password, note=data.note,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit(db, me, "generate", "batch", batch.id, quantity=data.quantity, plan=plan.code, router=rtr.name)
    db.commit()
    return BatchResult(batch=BatchOut.model_validate(batch), errors=errors[:50])


@router.get("/batches/{batch_id}/export.csv")
def export_batch(batch_id: int, db: Session = Depends(get_db), user: User = Depends(any_user)):
    stmt = _scope(select(Voucher).where(Voucher.batch_id == batch_id), user)
    rows = db.execute(stmt.order_by(Voucher.id)).scalars().all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["code", "password", "plan_id", "status", "price_htg", "price_usd"])
    for v in rows:
        w.writerow([v.code, v.password, v.plan_id, v.status.value, v.price_htg, v.price_usd])
    buf.seek(0)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename=hitprospot-lot-{batch_id}.csv"})


def _voucher(db: Session, voucher_id: int, user: User) -> Voucher:
    v = db.get(Voucher, voucher_id)
    if not v or (user.role == Role.reseller and v.reseller_id != user.reseller_id):
        raise HTTPException(404, "Code introuvable")
    return v


@router.post("/{voucher_id}/push")
def push_one(voucher_id: int, db: Session = Depends(get_db), me: User = Depends(staff)):
    v = _voucher(db, voucher_id, me)
    ok, errors = push_vouchers(db, v.router, [v])
    return {"ok": bool(ok), "errors": errors}


class SendCodeIn(BaseModel):
    phone: str = Field(min_length=8, max_length=40)


@router.post("/{voucher_id}/send-whatsapp")
def send_whatsapp_code(voucher_id: int, data: SendCodeIn, db: Session = Depends(get_db), me: User = Depends(any_user)):
    """Le vendeur envoie le code au client par WhatsApp (vente à distance)."""
    from ..services.notify import customer_phone, send_customer_code

    v = _voucher(db, voucher_id, me)
    if v.status not in (VoucherStatus.new, VoucherStatus.active):
        raise HTTPException(400, "Code expiré ou supprimé")
    if not customer_phone(data.phone):
        raise HTTPException(422, "Numéro invalide : 8 chiffres (Haïti) ou format international")
    plan = db.get(Plan, v.plan_id)
    n = send_customer_code(db, data.phone, v, plan.name if plan else "", force=True)
    audit(db, me, "voucher_whatsapp", "voucher", v.id)
    db.commit()
    if n.status != "sent":
        raise HTTPException(502, n.error or "Envoi impossible")
    return {"ok": True}


@router.post("/{voucher_id}/disable")
def disable(voucher_id: int, db: Session = Depends(get_db), me: User = Depends(staff)):
    return _set_disabled(db, voucher_id, me, True)


@router.post("/{voucher_id}/enable")
def enable(voucher_id: int, db: Session = Depends(get_db), me: User = Depends(staff)):
    return _set_disabled(db, voucher_id, me, False)


def _set_disabled(db, voucher_id, me, disabled: bool):
    v = _voucher(db, voucher_id, me)
    try:
        drv = get_driver(db, v.router)
        drv.set_user_disabled(v.code, disabled)
        drv.close()
    except RouterError as e:
        raise HTTPException(502, f"Routeur : {e}")
    if disabled:
        v.status = VoucherStatus.disabled
    elif v.status == VoucherStatus.disabled:
        v.status = VoucherStatus.active if v.first_login_at else VoucherStatus.new
    audit(db, me, "disable" if disabled else "enable", "voucher", v.id, code=v.code)
    db.commit()
    return VoucherOut.model_validate(v)


@router.post("/{voucher_id}/reset-device")
def reset_device(voucher_id: int, db: Session = Depends(get_db), me: User = Depends(staff)):
    """Délie le code de l'appareil enregistré (changement de téléphone, adresse MAC privée renouvelée)."""
    v = _voucher(db, voucher_id, me)
    try:
        drv = get_driver(db, v.router)
        drv.unbind_mac(v.code)
        drv.close()
    except RouterError as e:
        raise HTTPException(502, f"Routeur : {e}")
    audit(db, me, "reset_device", "voucher", v.id, code=v.code, old_mac=v.bound_mac)
    v.bound_mac = ""
    db.commit()
    return VoucherOut.model_validate(v)


@router.post("/{voucher_id}/sell")
def mark_sold(voucher_id: int, db: Session = Depends(get_db), me: User = Depends(staff)):
    """Enregistre la vente immédiatement (sans attendre la 1re connexion)."""
    v = _voucher(db, voucher_id, me)
    sale = record_sale(db, v)
    db.commit()
    return {"recorded": sale is not None}


@router.delete("/{voucher_id}", status_code=204)
def delete_voucher(voucher_id: int, db: Session = Depends(get_db), me: User = Depends(staff)):
    v = _voucher(db, voucher_id, me)
    if v.pushed:
        try:
            drv = get_driver(db, v.router)
            drv.remove_user(v.code)
            drv.close()
        except RouterError as e:
            raise HTTPException(502, f"Routeur : {e}")
    v.status, v.pushed = VoucherStatus.deleted, False
    refund_unused(db, v, me)  # code prépayé jamais utilisé : portefeuille recrédité
    audit(db, me, "delete", "voucher", v.id, code=v.code)
    db.commit()
