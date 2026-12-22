"""Bande passante avancée : file parente de répartition équitable et consommation temps réel."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import admin_only, staff
from ..mikrotik.base import RouterError
from ..mikrotik.factory import get_driver
from ..models import Router, User
from ..services import bandwidth as svc
from ..services.audit import audit
from ..services.locks import router_lock

router = APIRouter(prefix="/api/bandwidth", tags=["bandwidth"])


class ParentIn(BaseModel):
    enabled: bool = True
    down_mbps: int = Field(default=0, ge=0, le=100000)
    up_mbps: int = Field(default=0, ge=0, le=100000)
    # marge : limiter à 90 % de la capacité garde la latence basse (les files se remplissent chez nous,
    # pas dans l'antenne Starlink)
    headroom_pct: int = Field(default=90, ge=50, le=100)


def _router(db: Session, router_id: int) -> Router:
    r = db.get(Router, router_id)
    if not r:
        raise HTTPException(404, "Routeur introuvable")
    return r


@router.get("/routers/{router_id}")
def config(router_id: int, db: Session = Depends(get_db), _: User = Depends(staff)):
    _router(db, router_id)
    return {"config": svc.router_config(db, router_id), "suggested": svc.suggested_capacity(db, router_id)}


@router.get("/routers/{router_id}/live")
def live(router_id: int, db: Session = Depends(get_db), _: User = Depends(staff)):
    r = _router(db, router_id)
    try:
        drv = get_driver(db, r)
        try:
            return svc.live(db, r, drv)
        finally:
            drv.close()
    except RouterError as e:
        raise HTTPException(502, f"Routeur injoignable : {e}")


@router.post("/routers/{router_id}/parent")
def parent(router_id: int, data: ParentIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    r = _router(db, router_id)
    if data.enabled and not (data.down_mbps and data.up_mbps):
        raise HTTPException(400, "Indiquez la capacité descendante et montante du lien (Mb/s)")
    try:
        with router_lock(r.id):
            drv = get_driver(db, r)
            try:
                if data.enabled:
                    cfg = svc.apply_parent(db, r, drv, data.down_mbps, data.up_mbps, data.headroom_pct)
                else:
                    svc.remove_parent(db, r, drv)
                    cfg = None
            finally:
                drv.close()
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    except RouterError as e:
        db.rollback()
        raise HTTPException(502, f"Routeur injoignable : {e}")
    audit(db, me, "bandwidth_parent", "router", r.id, enabled=data.enabled, down_mbps=data.down_mbps, up_mbps=data.up_mbps)
    db.commit()
    return {"config": cfg}
