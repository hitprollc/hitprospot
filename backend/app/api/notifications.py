from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import admin_only, staff
from ..models import Notification, User
from ..services.notify import TZ, daily_report_text, notify

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("")
def list_notifications(db: Session = Depends(get_db), _: User = Depends(staff), limit: int = Query(50, ge=1, le=500)):
    rows = db.execute(select(Notification).order_by(Notification.id.desc()).limit(limit)).scalars().all()
    return [{"id": n.id, "kind": n.kind, "router_id": n.router_id, "recipient": n.recipient[:4] + "…" + n.recipient[-3:]
             if len(n.recipient) > 7 else n.recipient, "message": n.message, "status": n.status, "error": n.error,
             "created_at": n.created_at} for n in rows]


@router.post("/daily-report")
def send_daily_report(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    """Envoie immédiatement le rapport du jour (sans attendre l'heure programmée)."""
    res = notify(db, "daily_report", daily_report_text(db, datetime.now(TZ)))
    return {"sent": sum(n.status == "sent" for n in res), "errors": [n.error for n in res if n.status != "sent"]}
