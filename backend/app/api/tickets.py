"""Tickets imprimables (PDF A4 ou rouleau thermique 58 / 80 mm) et logo des tickets."""

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import admin_only, any_user
from ..models import Role, User, Voucher, VoucherStatus
from ..services import tickets as svc
from ..services.audit import audit

router = APIRouter(prefix="/api/tickets", tags=["tickets"])
PRINTABLE = (VoucherStatus.new, VoucherStatus.active)


@router.get("/pdf")
def tickets_pdf(db: Session = Depends(get_db), user: User = Depends(any_user), batch_id: int | None = None,
                ids: str = Query("", max_length=20000), fmt: str = Query("a4", pattern=r"^(a4|58|80)$"),
                currency: str = Query("HTG", pattern=r"^(HTG|USD)$"), lang: str = Query("fr", pattern=r"^(fr|en|ht)$")):
    q = select(Voucher)
    if user.role == Role.reseller:
        q = q.where(Voucher.reseller_id == (user.reseller_id or -1))
    if ids:
        try:
            id_list = [int(x) for x in ids.split(",") if x.strip()][:2000]
        except ValueError:
            raise HTTPException(400, "Liste de codes invalide")
        q = q.where(Voucher.id.in_(id_list))
    elif batch_id:
        q = q.where(Voucher.batch_id == batch_id, Voucher.status.in_(PRINTABLE))
    else:
        raise HTTPException(400, "Indiquez un lot ou des codes")
    vouchers = db.execute(q.order_by(Voucher.id)).scalars().all()
    if not vouchers:
        raise HTTPException(404, "Aucun code à imprimer")
    pdf = svc.build_pdf(db, vouchers, fmt, currency, lang)
    name = f"tickets-{'lot-' + str(batch_id) if batch_id and not ids else 'codes'}-{fmt}.pdf"
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


@router.get("/logo")
def get_logo(db: Session = Depends(get_db), _: User = Depends(any_user)):
    raw = svc.get_logo(db)
    if not raw:
        raise HTTPException(404)
    mime = "image/png" if raw[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
    return Response(raw, media_type=mime, headers={"Cache-Control": "no-store"})


@router.put("/logo", status_code=204)
def put_logo(data_url: str = Body(..., embed=True, max_length=420_000), db: Session = Depends(get_db),
             me: User = Depends(admin_only)):
    try:
        svc.set_logo(db, data_url)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit(db, me, "settings", "setting", "ticket_logo")
    db.commit()


@router.delete("/logo", status_code=204)
def delete_logo(db: Session = Depends(get_db), me: User = Depends(admin_only)):
    svc.set_logo(db, None)
    audit(db, me, "settings", "setting", "ticket_logo_deleted")
    db.commit()


