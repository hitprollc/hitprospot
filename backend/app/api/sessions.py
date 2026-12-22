from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import SessionLocal, get_db
from ..deps import any_user, staff
from ..mikrotik.base import RouterError
from ..mikrotik.factory import get_driver
from ..models import Plan, Reseller, Role, Router, User, Voucher
from ..schemas import SessionOut
from ..services.audit import audit

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


def _fetch(router_id: int):
    db = SessionLocal()
    try:
        r = db.get(Router, router_id)
        drv = get_driver(db, r)
        sessions = drv.list_active()
        drv.close()
        return r.id, r.name, sessions, None
    except RouterError as e:
        return router_id, "", [], str(e)
    finally:
        db.close()


@router.get("")
def list_sessions(router_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(any_user)):
    """Clients connectés en temps réel, interrogés directement sur les routeurs.

    Un revendeur autorisé (permission view_sessions) ne voit que les clients de ses propres codes.
    """
    reseller_id = None
    if user.role == Role.reseller:
        from ..services.resellers import permissions

        r = db.get(Reseller, user.reseller_id) if user.reseller_id else None
        if not r or not r.is_active or not permissions(r).get("view_sessions"):
            raise HTTPException(403, "Forbidden")
        reseller_id = r.id
    stmt = select(Router.id).where(Router.is_enabled.is_(True))
    if router_id:
        stmt = stmt.where(Router.id == router_id)
    ids = db.execute(stmt).scalars().all()
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_fetch, ids))
    items, errors = [], {}
    for rid, rname, sessions, err in results:
        if err:
            errors[rid] = err
            continue
        codes = [s.user for s in sessions]
        vmap = {v.code: v for v in db.execute(select(Voucher).where(Voucher.router_id == rid, Voucher.code.in_(codes))).scalars()} if codes else {}
        plans = {p.id: p.name for p in db.execute(select(Plan)).scalars()}
        for s in sessions:
            v = vmap.get(s.user)
            if reseller_id is not None and (not v or v.reseller_id != reseller_id):
                continue
            items.append(SessionOut(router_id=rid, router_name=rname, id=s.id, user=s.user, address=s.address, mac=s.mac,
                                    uptime_seconds=s.uptime_seconds, bytes_in=s.bytes_in, bytes_out=s.bytes_out,
                                    plan_name=plans.get(v.plan_id, "") if v else "", expires_at=v.expires_at if v else None))
    return {"items": items, "errors": errors}


@router.post("/{router_id}/kick/{session_id}", status_code=204)
def kick(router_id: int, session_id: str, db: Session = Depends(get_db), me: User = Depends(staff)):
    r = db.get(Router, router_id)
    if not r:
        raise HTTPException(404)
    try:
        drv = get_driver(db, r)
        drv.kick(session_id)
        drv.close()
    except RouterError as e:
        raise HTTPException(502, str(e))
    audit(db, me, "kick", "session", session_id, router=r.name)
    db.commit()
