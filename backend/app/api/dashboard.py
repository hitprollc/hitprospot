from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import any_user
from ..models import Plan, Role, Router, Sale, User, Voucher

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])
TZ = ZoneInfo("America/Port-au-Prince")


@router.get("")
def dashboard(db: Session = Depends(get_db), user: User = Depends(any_user), days: int = 30):
    days = max(1, min(days, 365))
    now = datetime.now(TZ)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=days - 1)
    reseller = user.reseller_id if user.role == Role.reseller else None

    sales_q = select(Sale).where(Sale.created_at >= start.astimezone(timezone.utc))
    v_q = select(Voucher.status, func.count()).group_by(Voucher.status)
    if user.role == Role.reseller:
        sales_q = sales_q.where(Sale.reseller_id == (reseller or -1))
        v_q = v_q.where(Voucher.reseller_id == (reseller or -1))
    sales = db.execute(sales_q).scalars().all()

    per_day = defaultdict(lambda: {"htg": 0.0, "usd": 0.0, "count": 0})
    per_plan = defaultdict(lambda: {"htg": 0.0, "count": 0})
    t = {"today": {"htg": 0.0, "usd": 0.0, "count": 0}, "week": {"htg": 0.0, "usd": 0.0, "count": 0},
         "period": {"htg": 0.0, "usd": 0.0, "count": 0}}
    week_start = today - timedelta(days=6)
    for s in sales:
        local = s.created_at.astimezone(TZ) if s.created_at.tzinfo else s.created_at.replace(tzinfo=timezone.utc).astimezone(TZ)
        key = local.strftime("%Y-%m-%d")
        h, u = float(s.amount_htg), float(s.amount_usd)
        for bucket, cond in (("today", local >= today), ("week", local >= week_start), ("period", True)):
            if cond:
                t[bucket]["htg"] += h
                t[bucket]["usd"] = round(t[bucket]["usd"] + u, 2)
                t[bucket]["count"] += 1
        per_day[key]["htg"] += h
        per_day[key]["usd"] = round(per_day[key]["usd"] + u, 2)
        per_day[key]["count"] += 1
        per_plan[s.plan_id]["htg"] += h
        per_plan[s.plan_id]["count"] += 1

    plans = {p.id: p for p in db.execute(select(Plan)).scalars()}
    series = []
    for i in range(days):
        d = (start + timedelta(days=i)).strftime("%Y-%m-%d")
        series.append({"date": d, **per_day.get(d, {"htg": 0.0, "usd": 0.0, "count": 0})})

    routers = db.execute(select(Router)).scalars().all()
    return {
        "revenue": t,
        "series": series,
        "top_plans": sorted(
            [{"plan_id": pid, "name": plans[pid].name if pid in plans else "?", "color": plans[pid].color if pid in plans else "#999", **v}
             for pid, v in per_plan.items()], key=lambda x: -x["htg"])[:6],
        "vouchers": {st.value: c for st, c in db.execute(v_q).all()},
        "routers": {
            "total": len(routers),
            "online": sum(1 for r in routers if r.online),
            "items": [{"id": r.id, "name": r.name, "online": r.online, "driver": r.driver.value,
                       "active": (r.stats or {}).get("active_count", 0), "cpu": (r.stats or {}).get("cpu_load"),
                       "last_seen_at": r.last_seen_at} for r in routers] if user.role != Role.reseller else [],
        },
        "active_sessions": sum((r.stats or {}).get("active_count", 0) for r in routers),
    }
