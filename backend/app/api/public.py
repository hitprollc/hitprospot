"""Routes publiques : pages du portail captif et achat en ligne (aucune authentification)."""
import hmac
import re

import httpx
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db

from ..models import Payment, PaymentStatus, Plan, Renewal, Router, Voucher
from ..payments.base import PaymentError
from ..payments.registry import enabled_providers, get_provider
from ..services import integrations
from ..services.payments import create_payment, fulfill, log_event, record_error
from ..services.portal import MIKROTIK_PAGES, login_url, plan_summary, preview, render_page
from ..services.ratelimit import Limiter
from ..services.settings_store import get_setting

router = APIRouter(tags=["public"])
buy_limiter = Limiter(max_hits=20, window=600)
renew_limiter = Limiter(max_hits=10, window=900)  # recherche de code : limite l'énumération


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


COOKIE = "hps_pay"
claim_limiter = Limiter(max_hits=8, window=900)


def _digits(v: str) -> str:
    return re.sub(r"\D", "", v or "")[-8:]


def _payment(db: Session, order_id: str) -> Payment:
    p = db.execute(select(Payment).where(Payment.order_id == order_id)).scalar_one_or_none()
    if not p:
        raise HTTPException(404)
    return p


def _authorized(p: Payment, request: Request, t: str = "") -> bool:
    """Seul le navigateur de l'acheteur (jeton dans l'URL ou cookie posé à l'achat) voit le code."""
    if not p.access_token:
        return False
    if t and hmac.compare_digest(t, p.access_token):
        return True
    ck = request.cookies.get(COOKIE, "")
    order, _, tok = ck.partition(".")
    return order == p.order_id and bool(tok) and hmac.compare_digest(tok, p.access_token)


def _result_url(p: Payment) -> str:
    return f"/buy/result/{p.order_id}?t={p.access_token}"


@router.get("/buy/demo-pay", response_class=HTMLResponse)
def demo_pay(order: str, request: Request, t: str = "", db: Session = Depends(get_db)):
    p = db.execute(select(Payment).where(Payment.order_id == order, Payment.provider == "demo")).scalar_one_or_none()
    if not p or not _authorized(p, request, t):
        raise HTTPException(404)
    return HTMLResponse(render_page(db, p.router, "demo_pay.html", payment=p))


@router.get("/buy/result/{order_id}", response_class=HTMLResponse)
def buy_result(order_id: str, request: Request, t: str = "", error: str = "", db: Session = Depends(get_db)):
    p = _payment(db, order_id)
    allowed = _authorized(p, request, t)
    v = db.get(Voucher, p.voucher_id) if (p.voucher_id and allowed) else None
    renewal = None
    if p.renew_voucher_id and allowed and p.status == PaymentStatus.paid:
        renewal = db.execute(select(Renewal).where(Renewal.payment_id == p.id)).scalar_one_or_none()
        v = db.get(Voucher, p.renew_voucher_id) if renewal else None
    prov = get_provider(p.provider, db)
    return HTMLResponse(render_page(db, p.router, "buy_result.html", payment=p, voucher=v, manual=bool(prov and prov.manual),
                                    allowed=allowed, error=error, plan_summary=plan_summary(p.plan), renewal=renewal,
                                    login_url=login_url(p.router, v.code, v.password) if v else "",
                                    save_url=f"/app/?r={p.router_id}&order={p.order_id}&t={p.access_token}"
                                    if v and get_setting(db, "client_app").get("enabled") else ""))


@router.post("/buy/result/{order_id}/claim")
def claim(order_id: str, request: Request, phone: str = Form(""), db: Session = Depends(get_db)):
    """Le client a perdu le lien (navigateur du portail fermé) : il prouve l'achat avec le numéro payeur."""
    ip = request.client.host if request.client else "?"
    key = f"{ip}:{order_id}"
    if not claim_limiter.allow(key) or not claim_limiter.allow(order_id):
        raise HTTPException(429, "Trop de tentatives")
    claim_limiter.hit(key)
    claim_limiter.hit(order_id)
    p = _payment(db, order_id)
    given, known = _digits(phone), _digits(p.payer_phone)
    if len(given) >= 8 and known and hmac.compare_digest(given, known):
        log_event(db, p.id, "claimed", ip=ip)
        db.commit()
        return RedirectResponse(_result_url(p), status_code=303)
    log_event(db, p.id, "claim_failed", ip=ip)
    db.commit()
    return RedirectResponse(f"/buy/result/{order_id}?error=1", status_code=303)


@router.get("/buy/{router_id}", response_class=HTMLResponse)
def buy_page(router_id: int, db: Session = Depends(get_db), error: str = "", renew_code: str = ""):
    r = _router(db, router_id)
    provs = [get_provider(n, db) for n in enabled_providers(db)]
    return HTMLResponse(render_page(db, r, "buy.html", providers=[{"name": p.name, "label": p.label, "currency": p.currency} for p in provs], error=error,
                                    renew_code=re.sub(r"[^A-Za-z0-9_-]", "", renew_code)[:40]))


class BuyError(Exception):
    """Message montré au client (formulaire ou application)."""


def start_purchase(db: Session, ip: str, router_id: int, plan_id: int, provider: str, phone: str = "",
                   renew_code: str = "", promo: str = "") -> tuple[Payment, str]:
    """Crée la commande et renvoie (paiement, URL du fournisseur). Partagé par le formulaire et l'application."""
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
        raise BuyError(f"Prix {currency} non défini pour ce forfait")
    renew = None
    renew_code = re.sub(r"\s+", "", renew_code)[:40]
    if renew_code:
        # renouvellement : le client garde son code, la durée s'ajoute après paiement
        from ..services.renewals import RENEWABLE

        if not renew_limiter.allow(ip):
            raise HTTPException(429, "Trop de demandes")
        renew_limiter.hit(ip)
        renew = db.execute(select(Voucher).where(Voucher.router_id == r.id, Voucher.code == renew_code,
                                                 Voucher.status.in_(RENEWABLE))).scalar_one_or_none()
        if not renew:
            raise BuyError("Code introuvable / Kòd la pa egziste")
    promo_obj, discount = None, None
    if promo.strip():
        from ..services.promos import PromoError, check

        if not renew_limiter.allow(ip):  # limite aussi la recherche de codes promo
            raise HTTPException(429, "Trop de demandes")
        try:
            promo_obj, discount = check(db, promo, plan, currency, renewal=renew is not None)
        except PromoError as e:
            renew_limiter.hit(ip)
            raise BuyError(str(e))
    pay = create_payment(db, provider, plan, r, currency, phone[:40], renew_voucher=renew, promo=promo_obj,
                         **({"discount": discount} if discount else {}))
    try:
        res = prov.create(pay, f"{integrations.public_url(db)}/api/public/payments/{provider}/return?t={pay.access_token}")
    except (PaymentError, httpx.HTTPError) as e:
        pay.raw = {"error": str(e)[:300]}
        pay.status = PaymentStatus.failed
        log_event(db, pay.id, "create_error", error=e)
        db.commit()
        raise BuyError("Paiement indisponible")
    pay.provider_reference = res.provider_reference
    db.commit()
    return pay, res.redirect_url


def set_order_cookie(resp, request: Request, pay: Payment) -> None:
    resp.set_cookie(COOKIE, f"{pay.order_id}.{pay.access_token}", max_age=86400 * 2, httponly=True, samesite="lax",
                    secure=request.url.scheme == "https", path="/")


@router.post("/buy/{router_id}")
def buy(router_id: int, request: Request, plan_id: int = Form(...), provider: str = Form(...), phone: str = Form(""),
        renew_code: str = Form(""), promo: str = Form(""), db: Session = Depends(get_db)):
    from urllib.parse import quote

    ip = request.client.host if request.client else "?"
    try:
        pay, url = start_purchase(db, ip, router_id, plan_id, provider, phone, renew_code, promo)
    except BuyError as e:
        return RedirectResponse(f"/buy/{router_id}?error={quote(str(e))}", status_code=303)
    resp = RedirectResponse(url, status_code=303)
    set_order_cookie(resp, request, pay)
    return resp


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
    allowed = _authorized(p, request, params.get("t", ""))
    if provider == "demo" and not allowed:
        raise HTTPException(404)
    log_event(db, p.id, "return", params={k: v for k, v in params.items() if k != "t"})
    db.commit()
    # Le retour du navigateur n'est qu'un signal : le statut payé vient TOUJOURS d'une vérification
    # serveur auprès du fournisseur (verify), jamais des paramètres de l'URL.
    if p.status == PaymentStatus.pending and prov.is_final_failure(p, params) and allowed:
        p.status = PaymentStatus.cancelled
        log_event(db, p.id, "cancelled_by_customer")
        db.commit()
    elif p.status != PaymentStatus.paid and not prov.manual:
        try:
            fulfill(db, p, prov.verify(p, params), keep_pending=True)
        except (PaymentError, httpx.HTTPError) as e:
            record_error(db, p.id, "verify_error", e)  # le worker revérifiera
    return RedirectResponse(_result_url(p) if allowed else f"/buy/result/{p.order_id}", status_code=303)


@router.get("/buy/manual/{order_id}", response_class=HTMLResponse)
def manual_page(order_id: str, request: Request, t: str = "", db: Session = Depends(get_db)):
    p = db.execute(select(Payment).where(Payment.order_id == order_id)).scalar_one_or_none()
    prov = get_provider(p.provider, db) if p else None
    if not p or not prov or not prov.manual or not _authorized(p, request, t):
        raise HTTPException(404)
    return HTMLResponse(render_page(db, p.router, "buy_manual.html", payment=p, provider=prov, cfg=prov.cfg))


@router.post("/buy/manual/{order_id}")
def manual_submit(order_id: str, request: Request, t: str = "", payer_name: str = Form(""), confirmation: str = Form(""),
                  db: Session = Depends(get_db)):
    p = db.execute(select(Payment).where(Payment.order_id == order_id)).scalar_one_or_none()
    if not p or p.status != PaymentStatus.pending or not _authorized(p, request, t):
        raise HTTPException(404)
    p.raw = {**(p.raw or {}), "payer_name": payer_name[:120], "confirmation": confirmation[:120], "declared": True}
    log_event(db, p.id, "declared")
    db.commit()
    return RedirectResponse(_result_url(p), status_code=303)
