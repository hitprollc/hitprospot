"""Bande passante avancée (module 7) : rate-limit RouterOS complet par forfait (rafale, priorité,
débit garanti), usage raisonnable (FUP), file parente de répartition équitable et vue temps réel.

Tout repose sur les mécanismes natifs du hotspot MikroTik : chaque client connecté reçoit une file
simple dynamique dont les limites viennent du profil de son forfait. Avec la file parente
« hps-total », ces files partagent la capacité réelle du lien (HTB) : un client ne peut pas
dépasser son forfait, et en cas de saturation chacun garde au moins son débit garanti, la
priorité départageant le reste.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..mikrotik.base import format_rate, parse_rate
from ..models import Plan, Router, Voucher, VoucherStatus, WanLink, utcnow
from .settings_store import get_setting, set_setting

PARENT_QUEUE = "hps-total"
BURST_TIME_DEFAULT = 16  # s, valeur usuelle MikroTik


def rate_limit(plan: Plan, fup: bool = False) -> str:
    """Chaîne rate-limit du profil hotspot (vue du client : montant/descendant).

    Format RouterOS : rx/tx [rafale-rx/tx [seuil-rx/tx [durée-rx/tx [priorité [garanti-rx/tx]]]]]
    """
    if fup:
        base = f"{plan.fup_rate_up or plan.rate_up}/{plan.fup_rate_down or plan.rate_down}"
        return base if plan.priority == 8 else f"{base} 0/0 0/0 0/0 {plan.priority}"
    base = f"{plan.rate_up}/{plan.rate_down}"
    burst = bool(plan.burst_down or plan.burst_up)
    if not burst and plan.priority == 8 and not (plan.min_down or plan.min_up):
        return base
    if burst:
        up, down = parse_rate(plan.rate_up), parse_rate(plan.rate_down)
        b = f"{plan.burst_up or plan.rate_up}/{plan.burst_down or plan.rate_down}"
        # seuil = 3/4 du débit du forfait : la rafale n'est accordée qu'après une période calme
        th = f"{format_rate(up * 3 // 4)}/{format_rate(down * 3 // 4)}"
        t = plan.burst_time or BURST_TIME_DEFAULT
        parts = [base, b, th, f"{t}/{t}"]
    else:
        parts = [base, "0/0", "0/0", "0/0"]
    parts.append(str(plan.priority))
    if plan.min_down or plan.min_up:
        parts.append(f"{plan.min_up or '0'}/{plan.min_down or '0'}")
    return " ".join(parts)


def check_plan(data: dict) -> None:
    """Cohérence des réglages avancés (ValueError en français)."""
    up, down = parse_rate(data.get("rate_up")), parse_rate(data.get("rate_down"))
    for key, ref, label in (("burst_down", down, "rafale descendante"), ("burst_up", up, "rafale montante")):
        if data.get(key) and parse_rate(data[key]) <= ref:
            raise ValueError(f"la {label} doit être supérieure au débit du forfait")
    for key, ref, label in (("min_down", down, "débit garanti descendant"), ("min_up", up, "débit garanti montant")):
        if data.get(key) and parse_rate(data[key]) > ref:
            raise ValueError(f"le {label} ne peut pas dépasser le débit du forfait")
    if data.get("fup_bytes"):
        if not (data.get("fup_rate_down") or data.get("fup_rate_up")):
            raise ValueError("indiquez le débit réduit appliqué après le seuil d'usage raisonnable")
        if data.get("data_limit_bytes") and data["fup_bytes"] >= data["data_limit_bytes"]:
            raise ValueError("le seuil d'usage raisonnable doit être inférieur au quota de données")
        for key, ref in (("fup_rate_down", down), ("fup_rate_up", up)):
            if data.get(key) and parse_rate(data[key]) >= ref:
                raise ValueError("le débit réduit doit être inférieur au débit du forfait")


# -- file parente par routeur ---------------------------------------------------
def router_config(db: Session, router_id: int) -> dict | None:
    return (get_setting(db, "bandwidth").get("routers") or {}).get(str(router_id))


def parent_for(db: Session, router: Router | None) -> str:
    """Nom de la file parente à indiquer dans les profils ("" = ne pas toucher au réglage)."""
    return PARENT_QUEUE if router is not None and router_config(db, router.id) else ""


def suggested_capacity(db: Session, router_id: int) -> dict:
    """Capacité tirée des liens WAN déclarés : somme en répartition, sinon le lien principal."""
    links = db.execute(select(WanLink).where(WanLink.router_id == router_id, WanLink.enabled.is_(True))
                       .order_by(WanLink.priority)).scalars().all()
    if not links:
        return {"down_mbps": 0, "up_mbps": 0}
    balance = [link for link in links if link.role == "balance"]
    if balance:
        return {"down_mbps": sum(x.capacity_down_mbps for x in balance), "up_mbps": sum(x.capacity_up_mbps for x in balance)}
    return {"down_mbps": links[0].capacity_down_mbps, "up_mbps": links[0].capacity_up_mbps}


def save_router_config(db: Session, router_id: int, cfg: dict | None) -> None:
    current = get_setting(db, "bandwidth")
    routers = dict(current.get("routers") or {})
    if cfg is None:
        routers.pop(str(router_id), None)
    else:
        routers[str(router_id)] = cfg
    set_setting(db, "bandwidth", {**current, "routers": routers})


def apply_parent(db: Session, router: Router, drv, down_mbps: int, up_mbps: int, headroom_pct: int) -> dict:
    """Crée / met à jour la file parente et y rattache les profils des forfaits actifs."""
    from .vouchers import ensure_profiles

    target = drv.hotspot_interface(router.hotspot_server)
    if not target:
        raise ValueError(f"serveur hotspot « {router.hotspot_server} » introuvable sur le routeur")
    down = down_mbps * 1_000_000 * headroom_pct // 100
    up = up_mbps * 1_000_000 * headroom_pct // 100
    max_limit = f"{format_rate(up)}/{format_rate(down)}"
    drv.ensure_queue(PARENT_QUEUE, target, max_limit, "HitProSpot: capacite totale du hotspot")
    cfg = {"down_mbps": down_mbps, "up_mbps": up_mbps, "headroom_pct": headroom_pct, "target": target,
           "max_limit": max_limit, "applied_at": utcnow().isoformat()}
    save_router_config(db, router.id, cfg)
    for plan in db.execute(select(Plan).where(Plan.is_active.is_(True))).scalars():
        ensure_profiles(db, drv, router, plan)
    return cfg


def remove_parent(db: Session, router: Router, drv) -> None:
    from .vouchers import ensure_profiles

    save_router_config(db, router.id, None)
    for plan in db.execute(select(Plan)).scalars():
        ensure_profiles(db, drv, router, plan, detach=True)
    drv.remove_queue(PARENT_QUEUE)


# -- vue temps réel ---------------------------------------------------------------
def live(db: Session, router: Router, drv) -> dict:
    queues = drv.queues()
    parent = next((q for q in queues if q["name"] == PARENT_QUEUE and not q["dynamic"]), None)
    clients = []
    for q in queues:
        name = q["name"]
        if not (q["dynamic"] and name.startswith("<hotspot-") and name.endswith(">")):
            continue
        clients.append({"code": name[9:-1], "address": q["target"].split("/")[0], "rate_down": q["rate_down"],
                        "rate_up": q["rate_up"], "max_limit": q["max_limit"], "parent": q["parent"]})
    codes = [c["code"] for c in clients]
    vouchers = {v.code: v for v in db.execute(select(Voucher).where(Voucher.router_id == router.id, Voucher.code.in_(codes))).scalars()} if codes else {}
    plans = {p.id: p for p in db.execute(select(Plan)).scalars()}
    total_down = sum(c["rate_down"] for c in clients)
    total_up = sum(c["rate_up"] for c in clients)
    cfg = router_config(db, router.id)
    cap = cfg or suggested_capacity(db, router.id)
    cap_down = (cap.get("down_mbps") or 0) * 1_000_000
    fair = cap_down / len(clients) if clients and cap_down else 0
    for c in clients:
        v = vouchers.get(c["code"])
        plan = plans.get(v.plan_id) if v else None
        c["plan"] = plan.name if plan else ""
        c["fup"] = bool(v and v.fup_applied)
        c["share_pct"] = round(c["rate_down"] * 100 / total_down, 1) if total_down else 0
        # gros consommateur : plus de 2× sa part équitable alors que le lien est chargé à 70 % et plus
        c["heavy"] = bool(fair and cap_down and total_down >= 0.7 * cap_down and c["rate_down"] > 2 * fair)
    clients.sort(key=lambda c: c["rate_down"], reverse=True)
    return {
        "parent": parent, "config": cfg, "capacity": cap,
        "total": {"down": total_down, "up": total_up},
        "utilization_pct": round(total_down * 100 / cap_down, 1) if cap_down else None,
        "clients": clients,
        "active_codes": db.query(Voucher).filter(Voucher.router_id == router.id, Voucher.status == VoucherStatus.active).count(),
    }
