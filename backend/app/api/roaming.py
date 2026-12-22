"""Itinérance : la page de connexion d'un site (ou l'application) demande au VPS si le code saisi
vient d'un autre site, et le transfère avant la connexion. Voir services/roaming.py."""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Router
from ..services import roaming
from ..services.portal import login_url
from ..services.ratelimit import Limiter

router = APIRouter(tags=["public"])
# seules les recherches infructueuses comptent (énumération de codes)
fail_ip = Limiter(max_hits=30, window=900)
fail_router = Limiter(max_hits=200, window=3600)
# La page de connexion est servie par le routeur (http://10.x / nom DNS du hotspot) : réponse
# lisible depuis n'importe quelle origine, sans cookie ni identifiant (le code est la preuve).
CORS = {"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"}


def resolve(db: Session, ip: str, router_id: int, code: str, password: str, lang: str) -> dict:
    """{"status": local|moved|unknown|refused|off|limited, "message"?, "router_id"?}"""
    rt = db.get(Router, router_id)
    if not rt:
        return {"status": "unknown"}
    rkey = f"r{router_id}"
    if not fail_ip.allow(ip) or not fail_router.allow(rkey):
        return {"status": "limited"}
    code = roaming.clean(code)
    if len(code) < 3 or len(code) > 40:
        return {"status": "unknown"}
    try:
        found = roaming.find(db, router_id, code, password)
    except roaming.RoamError as e:
        return {"status": "refused", "message": roaming.message(e.key, lang)}
    if found.local:
        return {"status": "local", "router_id": router_id}
    if not found.voucher:
        fail_ip.hit(ip)
        fail_router.hit(rkey)
        return {"status": "unknown" if roaming.enabled(db) else "off"}
    try:
        v = roaming.transfer(db, found.voucher, rt)
    except roaming.RoamError as e:
        return {"status": "refused", "message": roaming.message(e.key, lang)}
    return {"status": "moved", "router_id": rt.id, "login_url": login_url(rt, v.code, v.password)}


@router.post("/api/public/roam")
def roam(request: Request, r: int = Form(...), username: str = Form(..., max_length=40),
         password: str = Form("", max_length=40), lang: str = Form("fr", max_length=2), db: Session = Depends(get_db)):
    """Appelé par la page de connexion du hotspot juste avant la connexion (formulaire simple : pas
    de requête préalable CORS)."""
    ip = request.client.host if request.client else "?"
    out = resolve(db, ip, r, username, password, lang)
    out.pop("login_url", None)  # la page soumet elle-même le formulaire
    return JSONResponse(out, headers=CORS)
