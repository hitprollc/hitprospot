"""Routes publiques : pages du portail captif et achat en ligne (aucune authentification)."""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
import httpx

from ..models import Payment, PaymentStatus, Plan, Router, Voucher
from ..payments.base import PaymentError
from ..payments.registry import enabled_providers, get_provider
from ..services import integrations
from ..services.payments import create_payment, fulfill
from ..services.portal import MIKROTIK_PAGES, login_url, plan_summary, preview, render_page
from ..services.ratelimit import Limiter

router = APIRouter(tags=["public"])
buy_limiter = Limiter(max_hits=20, window=600)


def _router(db: Session, router_id: int) -> Router:
    r = db.get(Router, router_id)
    if not r:
        raise HTTPException(404)
    return r


@router.get("/portal/{router_id}/{page}", response_class=HTMLResponse)
def portal_page(router_id: int, page: str, db: Session = Depends(get_db)):
    """Pages téléchargées par le MikroTik (contiennent les variables $(...) du hotspot)."""
    if page not in MIKROTIK_PAGES:
        raise HTTPException(404)
    return HTMLResponse(render_page(db, _router(db, router_id), page))


@router.get("/portal/{router_id}/preview/{page}", response_class=HTMLResponse)
def portal_preview(router_id: int, page: str, db: Session = Depends(get_db)):
    if page not in MIKROTIK_PAGES:
        raise HTTPException(404)
    return HTMLResponse(preview(render_page(db, _router(db, router_id), page)))


@router.get("/buy/demo-pay", response_class=HTMLResponse)
def demo_pay(order: str, db: Session = Depends(get_db)):
    p = db.execute(select(Payment).where(Payment.order_id == order, Payment.provider == "demo")).scalar_one_or_none()
    if not p:
        raise HTTPException(404)
    return HTMLResponse(render_page(db, p.router, "demo_pay.html", payment=p))


@router.get("/buy/result/{order_id}", response_class=HTMLResponse)
def buy_result(order_id: str, db: Session = Depends(get_db)):
    p = db.execute(select(Payment).where(Payment.order_id == order_id)).scalar_one_or_none()
    if not p:
        raise HTTPException(404)
    v = db.get(Voucher, p.voucher_id) if p.voucher_id else None
    prov = get_provider(p.provider, db)
    return HTMLResponse(render_page(db, p.router, "buy_result.html", payment=p, voucher=v, manual=bool(prov and prov.manual),
                                    plan_summary=plan_summary(p.plan), login_url=login_url(p.router, v.code, v.password) if v else ""))


@router.get("/buy/{router_id}", response_class=HTMLResponse)
def buy_page(router_id: int, db: Session = Depends(get_db), error: str = ""):
    r = _router(db, router_id)
    provs = [get_provider(n, db) for n in enabled_providers(db)]
    return HTMLResponse(render_page(db, r, "buy.html", providers=[{"name": p.name, "label": p.label, "currency": p.currency} for p in provs], error=error))


@router.post("/buy/{router_id}")
def buy(router_id: int, request: Request, plan_id: int = Form(...), provider: str = Form(...), phone: str = Form(""),
        db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "?"
    if not buy_limiter.allow(ip):
        raise HTTPException(429, "Trop de demandes")
    buy_limiter.hit(ip)
    r = _router(db, router_id)
    plan = db.get(Plan, plan_id)
    if not plan or not plan.is_active or not plan.is_public or provider not in enabled_providers(db):
        raise HTTPException(400, "Choix invalide")
    prov = get_provider(provider, db)
    currency = prov.currency
    if (plan.price_usd if currency == "USD" else plan.price_htg) <= 0:
        return RedirectResponse(f"/buy/{router_id}?error=Prix+{currency}+non+défini+pour+ce+forfait", status_code=303)
    pay = create_payment(db, provider, plan, r, currency, phone[:40])
    try:
        res = prov.create(pay, f"{integrations.public_url(db)}/api/public/payments/{provider}/return")
    except PaymentError as e:
        pay.raw = {"error": str(e)}
        db.commit()
        return RedirectResponse(f"/buy/{router_id}?error=Paiement+indisponible", status_code=303)
    pay.provider_reference = res.provider_reference
    db.commit()
    return RedirectResponse(res.redirect_url, status_code=303)


@router.get("/api/public/payments/{provider}/return")
def payment_return(provider: str, request: Request, db: Session = Depends(get_db)):
    prov = get_provider(provider, db)
    if not prov:
        raise HTTPException(404)
    params = dict(request.query_params)
    try:
        order_id = prov.order_from_params(params)
    except PaymentError:
        order_id = None
    p = db.execute(select(Payment).where(Payment.order_id == (order_id or ""), Payment.provider == provider)).scalar_one_or_none() if order_id else None
    if not p:
        raise HTTPException(404, "Commande introuvable")
    if p.status == PaymentStatus.pending:
        if prov.is_final_failure(p, params):
            p.status = PaymentStatus.cancelled
            db.commit()
        else:
            try:
                fulfill(db, p, prov.verify(p, params), keep_pending=True)
            except (PaymentError, httpx.HTTPError):
                pass  # le worker revérifiera
    return RedirectResponse(f"/buy/result/{p.order_id}", status_code=303)


@router.get("/buy/manual/{order_id}", response_class=HTMLResponse)
def manual_page(order_id: str, db: Session = Depends(get_db)):
    p = db.execute(select(Payment).where(Payment.order_id == order_id)).scalar_one_or_none()
    prov = get_provider(p.provider, db) if p else None
    if not p or not prov or not prov.manual:
        raise HTTPException(404)
    return HTMLResponse(render_page(db, p.router, "buy_manual.html", payment=p, provider=prov, cfg=prov.cfg))


@router.post("/buy/manual/{order_id}")
def manual_submit(order_id: str, payer_name: str = Form(""), confirmation: str = Form(""), db: Session = Depends(get_db)):
    p = db.execute(select(Payment).where(Payment.order_id == order_id)).scalar_one_or_none()
    if not p or p.status != PaymentStatus.pending:
        raise HTTPException(404)
    p.raw = {**(p.raw or {}), "payer_name": payer_name[:120], "confirmation": confirmation[:120], "declared": True}
    db.commit()
    return RedirectResponse(f"/buy/result/{order_id}", status_code=303)
