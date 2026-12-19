from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import staff
from ..models import Router, SecurityEvent, User

router = APIRouter(prefix="/api/security", tags=["security"])


@router.get("/events")
def events(db: Session = Depends(get_db), _: User = Depends(staff), router_id: int | None = None, kind: str | None = None,
           page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=500)):
    """Tentatives refusées remontées par les routeurs : code lié à un autre appareil, mauvais code,
    trop d'appareils, partage de connexion probable (TTL)."""
    stmt = select(SecurityEvent)
    if router_id:
        stmt = stmt.where(SecurityEvent.router_id == router_id)
    if kind:
        stmt = stmt.where(SecurityEvent.kind == kind)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar()
    rows = db.execute(stmt.order_by(SecurityEvent.id.desc()).offset((page - 1) * size).limit(size)).scalars().all()
    names = dict(db.execute(select(Router.id, Router.name)).all())
    return {"total": total, "items": [{"id": e.id, "router": names.get(e.router_id, ""), "kind": e.kind, "code": e.code,
                                       "mac": e.mac, "ip": e.ip, "message": e.message, "created_at": e.created_at} for e in rows]}
