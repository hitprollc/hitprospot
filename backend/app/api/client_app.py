"""API publique de l'application client (/app) : sans compte, accessible sans code via le walled garden.

Sécurité : le code Wi-Fi est le secret du client ; les recherches de codes inconnus sont limitées
(par adresse IP et par routeur) ; aucun code n'est renvoyé sans le jeton de la commande.
"""
import hmac
import re
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Payment, PaymentStatus, PushSubscription, PushTarget, Renewal, Router, Voucher, VoucherStatus
from ..payments.registry import enabled_providers, get_provider
from ..services import client_app as svc
from ..services.portal import login_url
from ..services.ratelimit import Limiter
from ..services.settings_store import get_setting
from .public import BuyError, set_order_cookie, start_purchase

router = APIRouter(prefix="/api/public/app", tags=["client-app"])
lookup_fail_ip = Limiter(max_hits=20, window=900)  # codes inconnus par adresse IP
lookup_fail_router = Limiter(max_hits=200, window=3600)  # tous clients d'un routeur (même IP publique NAT)
push_limiter = Limiter(max_hits=30, window=3600)
# Services push des navigateurs (Chrome/Android, Firefox, Safari/iOS, Edge) : jamais d'autre destination
PUSH_HOSTS = ("fcm.googleapis.com", "push.services.mozilla.com", "push.apple.com", "notify.windows.com")


def _enabled(db: Session) -> dict:
    cfg = get_setting(db, "client_app")
    if not cfg.get("enabled"):
        raise HTTPException(404, "Application désactivée")
    return cfg


def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"


@router.get("/privacy", response_class=HTMLResponse, include_in_schema=False)
def privacy(db: Session = Depends(get_db)):
    """Politique de confidentialité (exigée par le Play Store) : /api/public/app/privacy et /privacy."""
    from ..services import integrations
    from ..services.portal import env

    company = get_setting(db, "company")
    contact = " · ".join(x for x in (company.get("phone"), company.get("whatsapp") and f"WhatsApp {company['whatsapp']}",
                                    company.get("address")) if x) or "—"
    return HTMLResponse(env.get_template("privacy.html").render(
        company=company.get("name") or "HitProSpot", url=integrations.public_url(db), contact=contact, updated="2026-12"))


@router.get("/routers")
def routers(db: Session = Depends(get_db)):
    _enabled(db)
    rows = db.execute(select(Router).order_by(Router.name)).scalars().all()
    return [{"id": r.id, "name": r.name, "site": r.site.name if r.site else ""} for r in rows]


@router.get("/config")
def config(r: int | None = None, db: Session = Depends(get_db)):
    """Tout ce que l'application affiche : marque, forfaits, moyens de paiement, clé push."""
    cfg = _enabled(db)
    from ..services.webpush import keys

    company = get_setting(db, "company")
    portal = get_setting(db, "portal")
    currency = get_setting(db, "currency")["default"]
    rt = db.get(Router, r) if r else None
    provs = [get_provider(n, db) for n in enabled_providers(db)]
    return {
        "company": company.get("name") or "HitProSpot",
        "title": portal.get("title") or company.get("name") or "Wi-Fi",
        "color": portal.get("primary_color") or "#4f46e5",
        "currency": currency,
        "support_whatsapp": cfg.get("support_whatsapp") or company.get("whatsapp") or "",
        "router": {"id": rt.id, "name": rt.name, "site": rt.site.name if rt.site else ""} if rt else None,
        "plans": svc.plans_for(db, currency),
        "providers": [{"name": p.name, "label": p.label, "currency": p.currency, "manual": bool(p.manual)} for p in provs],
        "online_payment": bool(provs) and bool(portal.get("online_payment", True)),
        "push_public_key": keys(db)[0] if cfg.get("expiry_warning_minutes") else "",
        "expiry_warning_minutes": cfg.get("expiry_warning_minutes") or 0,
        "roaming": bool(get_setting(db, "roaming").get("enabled")),
    }


class CodeRef(BaseModel):
    router_id: int
    code: str = Field(min_length=3, max_length=40)
    password: str = Field("", max_length=40)


class StatusIn(BaseModel):
    codes: list[CodeRef] = Field(max_length=10)


def _find(db: Session, ref: CodeRef) -> Voucher | None:
    code = re.sub(r"\s+", "", ref.code)
    v = db.execute(select(Voucher).where(Voucher.router_id == ref.router_id, Voucher.code == code)).scalar_one_or_none()
    if v is None:
        # code d'un autre site (itinérance active) ou transféré depuis : retrouvé avec son mot de passe
        pw = re.sub(r"\s+", "", ref.password) or code
        cond = Voucher.roamed_at.is_not(None)
        if get_setting(db, "roaming").get("enabled"):
            cond = cond | Voucher.status.in_([VoucherStatus.new, VoucherStatus.active])
        rows = [x for x in db.execute(select(Voucher).where(Voucher.code == code, cond)).scalars() if x.password == pw]
        v = rows[0] if len(rows) == 1 else None
    return v


@router.post("/codes/status")
def codes_status(data: StatusIn, request: Request, db: Session = Depends(get_db)):
    """État des codes enregistrés sur le téléphone (temps et données restants)."""
    _enabled(db)
    ip = _ip(request)
    out = []
    for ref in data.codes:
        rkey = f"r{ref.router_id}"
        if not lookup_fail_ip.allow(ip) or not lookup_fail_router.allow(rkey):
            raise HTTPException(429, "Trop de tentatives, réessayez plus tard")
        v = _find(db, ref)
        if not v or v.status.value == "deleted":
            lookup_fail_ip.hit(ip)
            lookup_fail_router.hit(rkey)
            out.append({"code": ref.code, "router_id": ref.router_id, "status": "unknown"})
            continue
        out.append(svc.code_status(v, v.router, ref.password or ref.code))
    return out


class RoamIn(BaseModel):
    router_id: int  # site où se trouve le téléphone
    code: str = Field(min_length=3, max_length=40)
    password: str = Field("", max_length=40)
    lang: str = Field("ht", pattern="^(fr|ht|en)$")


@router.post("/codes/roam")
def codes_roam(data: RoamIn, request: Request, db: Session = Depends(get_db)):
    """Utiliser ici un code acheté sur un autre site (transfert avec le temps et les données restants)."""
    _enabled(db)
    from .roaming import resolve

    out = resolve(db, _ip(request), data.router_id, data.code, data.password, data.lang)
    if out["status"] == "limited":
        raise HTTPException(429, "Trop de tentatives, réessayez plus tard")
    return out


class BuyIn(BaseModel):
    router_id: int
    plan_id: int
    provider: str = Field(max_length=20)
    phone: str = Field("", max_length=40)
    renew_code: str = Field("", max_length=40)
    promo: str = Field("", max_length=30)


@router.post("/buy")
def buy(data: BuyIn, request: Request, db: Session = Depends(get_db)):
    """Crée la commande ; l'application garde (commande, jeton) puis ouvre la page du fournisseur."""
    _enabled(db)
    try:
        pay, url = start_purchase(db, _ip(request), data.router_id, data.plan_id, data.provider, data.phone,
                                  data.renew_code, data.promo)
    except BuyError as e:
        raise HTTPException(400, str(e))
    resp = JSONResponse({"order_id": pay.order_id, "token": pay.access_token, "redirect_url": url,
                         "amount": str(pay.amount), "currency": pay.currency})
    set_order_cookie(resp, request, pay)  # la page de résultat du portail affiche aussi le code
    return resp


@router.get("/orders/{order_id}")
def order(order_id: str, t: str, db: Session = Depends(get_db)):
    """Résultat d'une commande de l'application (le jeton reçu à la création est obligatoire)."""
    _enabled(db)
    p = db.execute(select(Payment).where(Payment.order_id == order_id)).scalar_one_or_none()
    if not p or not p.access_token or not hmac.compare_digest(t, p.access_token):
        raise HTTPException(404)
    out = {"order_id": p.order_id, "status": p.status.value, "router_id": p.router_id, "renewal": bool(p.renew_voucher_id)}
    v = None
    if p.status == PaymentStatus.paid:
        if p.renew_voucher_id:
            if db.execute(select(Renewal.id).where(Renewal.payment_id == p.id)).first():
                v = db.get(Voucher, p.renew_voucher_id)
        elif p.voucher_id:
            v = db.get(Voucher, p.voucher_id)
    if v:
        out.update(code=v.code, password=v.password, login_url=login_url(v.router, v.code, v.password))
    return out


class PushKeys(BaseModel):
    p256dh: str = Field(max_length=255)
    auth: str = Field(max_length=64)


class PushSub(BaseModel):
    endpoint: str = Field(max_length=1024)
    keys: PushKeys


class PushIn(BaseModel):
    subscription: PushSub
    lang: str = Field("fr", pattern="^(fr|ht|en)$")
    codes: list[CodeRef] = Field(default_factory=list, max_length=10)


def _check_endpoint(url: str) -> None:
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not any(host == h or host.endswith("." + h) for h in PUSH_HOSTS):
        raise HTTPException(422, "Service de notification non pris en charge")


@router.post("/push")
def push_subscribe(data: PushIn, request: Request, db: Session = Depends(get_db)):
    """Le téléphone s'abonne aux alertes d'expiration de ses codes."""
    _enabled(db)
    ip = _ip(request)
    if not push_limiter.allow(ip):
        raise HTTPException(429, "Trop de demandes")
    push_limiter.hit(ip)
    _check_endpoint(data.subscription.endpoint)
    sub = db.execute(select(PushSubscription).where(PushSubscription.endpoint == data.subscription.endpoint)).scalar_one_or_none()
    if not sub:
        sub = PushSubscription(endpoint=data.subscription.endpoint)
        db.add(sub)
    sub.p256dh, sub.auth, sub.lang = data.subscription.keys.p256dh, data.subscription.keys.auth, data.lang
    db.flush()
    wanted = set()
    for ref in data.codes:
        v = _find(db, ref)
        if v and (not v.password or (ref.password or ref.code) == v.password):
            wanted.add(v.id)
        else:
            lookup_fail_ip.hit(ip)  # même limite que la recherche de codes
    for t in db.execute(select(PushTarget).where(PushTarget.subscription_id == sub.id)).scalars():
        if t.voucher_id not in wanted:
            db.delete(t)  # code retiré du téléphone
        else:
            wanted.discard(t.voucher_id)
    for vid in wanted:
        db.add(PushTarget(subscription_id=sub.id, voucher_id=vid))
    db.commit()
    return {"ok": True, "codes": len(data.codes)}


class Unsub(BaseModel):
    endpoint: str = Field(max_length=1024)


@router.post("/push/unsubscribe")
def push_unsubscribe(data: Unsub, db: Session = Depends(get_db)):
    sub = db.execute(select(PushSubscription).where(PushSubscription.endpoint == data.endpoint)).scalar_one_or_none()
    if sub:
        db.delete(sub)
        db.commit()
    return {"ok": True}
