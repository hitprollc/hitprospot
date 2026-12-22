"""Supervision Starlink / multi-WAN : liens, mesures, interruptions, tests de débit, script de répartition."""
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import admin_only, staff
from ..mikrotik.base import RouterError
from ..mikrotik.factory import get_driver
from ..models import Router, SpeedTest, User, WanLink, WanSample, utcnow
from ..services import wan as svc
from ..services.audit import audit
from ..services.locks import router_lock

router = APIRouter(prefix="/api/wan", tags=["wan"])


class LinkIn(BaseModel):
    router_id: int
    name: str = Field(min_length=1, max_length=60)
    interface: str = Field(pattern=r"^[A-Za-z0-9_.\-]{1,60}$")
    gateway: str = Field(default="", max_length=64)
    kind: str = Field(default="starlink", pattern=r"^(starlink|fibre|4g|autre)$")
    role: str = Field(default="primary", pattern=r"^(primary|backup|balance)$")
    priority: int = Field(default=1, ge=1, le=20)
    weight: int = Field(default=1, ge=1, le=10)
    capacity_down_mbps: int = Field(default=0, ge=0, le=100000)
    capacity_up_mbps: int = Field(default=0, ge=0, le=100000)
    ping_target: str = Field(default="1.1.1.1", max_length=64)
    enabled: bool = True

    @field_validator("gateway", "ping_target")
    @classmethod
    def _ip(cls, v: str) -> str:
        if v:
            try:
                return svc._ip(v)
            except ValueError:
                raise ValueError("adresse IP invalide")
        return v


class ScriptIn(BaseModel):
    mode: str = Field(pattern=r"^(failover|balance)$")
    lan_interface: str = Field(default="bridge-hotspot", pattern=r"^[A-Za-z0-9_.\-]{1,60}$")


def _link(db: Session, link_id: int) -> WanLink:
    lk = db.get(WanLink, link_id)
    if not lk:
        raise HTTPException(404, "Lien introuvable")
    return lk


def _out(db: Session, lk: WanLink) -> dict:
    now = utcnow()
    today = now.astimezone(svc.TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    month = today.replace(day=1)

    def used(since):
        rx, tx = db.execute(select(func.coalesce(func.sum(WanSample.rx_bytes), 0), func.coalesce(func.sum(WanSample.tx_bytes), 0))
                            .where(WanSample.link_id == lk.id, WanSample.ts >= since)).one()
        return {"rx_bytes": int(rx), "tx_bytes": int(tx)}

    last_test = db.execute(select(SpeedTest).where(SpeedTest.link_id == lk.id).order_by(SpeedTest.id.desc()).limit(1)).scalar_one_or_none()
    return {
        **{c: getattr(lk, c) for c in ("id", "router_id", "name", "interface", "gateway", "kind", "role", "priority", "weight",
                                       "capacity_down_mbps", "capacity_up_mbps", "ping_target", "enabled", "online", "rx_bps",
                                       "tx_bps", "latency_ms", "loss_pct", "last_sample_at")},
        "availability": {"24h": svc.availability(db, lk.id, now - timedelta(hours=24)),
                         "7d": svc.availability(db, lk.id, now - timedelta(days=7)),
                         "30d": svc.availability(db, lk.id, now - timedelta(days=30))},
        "usage": {"today": used(today), "month": used(month)},
        "last_speedtest": {"ts": last_test.ts, "down_mbps": last_test.down_mbps, "status": last_test.status,
                           "error": last_test.error} if last_test else None,
    }


@router.get("")
def overview(db: Session = Depends(get_db), _: User = Depends(staff), router_id: int | None = None):
    q = select(WanLink).order_by(WanLink.router_id, WanLink.priority, WanLink.id)
    if router_id:
        q = q.where(WanLink.router_id == router_id)
    links = db.execute(q).scalars().all()
    return {"links": [_out(db, lk) for lk in links],
            "outages": svc.outages(db, [lk.id for lk in links], limit=30)}


@router.post("/links", status_code=201)
def create_link(data: LinkIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    if not db.get(Router, data.router_id):
        raise HTTPException(400, "Routeur invalide")
    if db.execute(select(WanLink.id).where(WanLink.router_id == data.router_id, WanLink.interface == data.interface)).first():
        raise HTTPException(409, "Cette interface est déjà déclarée")
    lk = WanLink(**data.model_dump())
    db.add(lk)
    db.flush()
    audit(db, me, "create", "wan_link", lk.id, name=lk.name, interface=lk.interface)
    db.commit()
    return _out(db, lk)


@router.put("/links/{link_id}")
def update_link(link_id: int, data: LinkIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    lk = _link(db, link_id)
    for k, v in data.model_dump(exclude={"router_id"}).items():
        setattr(lk, k, v)
    audit(db, me, "update", "wan_link", lk.id, name=lk.name)
    db.commit()
    return _out(db, lk)


@router.delete("/links/{link_id}", status_code=204)
def delete_link(link_id: int, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    lk = _link(db, link_id)
    audit(db, me, "delete", "wan_link", lk.id, name=lk.name)
    db.delete(lk)
    db.commit()


@router.get("/links/{link_id}/series")
def link_series(link_id: int, hours: int = Query(24, ge=1, le=24 * 30), db: Session = Depends(get_db), _: User = Depends(staff)):
    _link(db, link_id)
    return svc.series(db, link_id, hours)


@router.get("/links/{link_id}/usage")
def link_usage(link_id: int, days: int = Query(31, ge=1, le=90), db: Session = Depends(get_db), _: User = Depends(staff)):
    _link(db, link_id)
    return svc.usage_by_day(db, link_id, days)


@router.post("/routers/{router_id}/detect")
def detect(router_id: int, db: Session = Depends(get_db), _: User = Depends(admin_only)):
    r = db.get(Router, router_id)
    if not r:
        raise HTTPException(404)
    try:
        drv = get_driver(db, r)
        try:
            found = svc.detect(drv)
        finally:
            drv.close()
    except RouterError as e:
        raise HTTPException(502, f"Routeur : {e}")
    known = {lk.interface for lk in db.execute(select(WanLink).where(WanLink.router_id == r.id)).scalars()}
    return [{**f, "known": f["interface"] in known} for f in found]


@router.post("/routers/{router_id}/speedtest")
def speedtest(router_id: int, link_id: int | None = None, db: Session = Depends(get_db), me: User = Depends(staff)):
    r = db.get(Router, router_id)
    if not r:
        raise HTTPException(404)
    lk = _link(db, link_id) if link_id else None
    if lk and lk.router_id != r.id:
        raise HTTPException(400, "Lien d'un autre routeur")
    db.commit()
    with router_lock(r.id):
        try:
            drv = get_driver(db, r)
        except RouterError as e:
            raise HTTPException(502, f"Routeur : {e}")
        try:
            t = svc.speed_test(db, r, drv, lk)
        finally:
            drv.close()
    audit(db, me, "speedtest", "router", r.id, link=lk.name if lk else "", mbps=t.down_mbps)
    db.commit()
    return {"id": t.id, "status": t.status, "down_mbps": t.down_mbps, "seconds": t.seconds, "error": t.error, "ts": t.ts}


@router.get("/speedtests")
def speedtests(router_id: int | None = None, db: Session = Depends(get_db), _: User = Depends(staff)):
    q = select(SpeedTest).order_by(SpeedTest.id.desc()).limit(50)
    if router_id:
        q = q.where(SpeedTest.router_id == router_id)
    return [{"id": t.id, "link_id": t.link_id, "router_id": t.router_id, "ts": t.ts, "down_mbps": t.down_mbps,
             "seconds": t.seconds, "status": t.status, "error": t.error} for t in db.execute(q).scalars()]


@router.post("/routers/{router_id}/script")
def script(router_id: int, data: ScriptIn, db: Session = Depends(get_db), _: User = Depends(admin_only)):
    links = db.execute(select(WanLink).where(WanLink.router_id == router_id)).scalars().all()
    try:
        return {"script": svc.multiwan_script(links, data.mode, data.lan_interface)}
    except ValueError as e:
        raise HTTPException(400, str(e))
