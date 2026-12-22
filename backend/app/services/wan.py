"""Supervision des liens Internet (Starlink et autres) et configuration multi-WAN.

Mesures réelles prises par le MikroTik, à chaque synchronisation :
- débit descendant / montant : écart des compteurs de l'interface WAN entre deux mesures ;
- latence et perte : /ping vers une cible (1.1.1.1 par défaut). Si la table de routage du lien
  (hps-wan<id>) existe (script multi-WAN appliqué), le ping sort par CE lien ; sinon il sort par la
  route par défaut active (seul le lien principal est alors mesuré en latence) ;
- disponibilité et interruptions : un lien est « coupé » si son interface est tombée ou si 100 %
  des pings sont perdus. Chaque coupure est historisée (début, fin, durée) ;
- consommation : octets reçus + envoyés par lien, par jour.
Le test de débit télécharge un fichier de taille limitée (25 Mo par défaut) depuis le routeur ; il
est refusé si le lien est déjà chargé au-delà de 50 % de sa capacité, pour ne pas gêner les clients.
"""
from __future__ import annotations

import ipaddress
import logging
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import case, delete, func, select
from sqlalchemy.orm import Session

from ..mikrotik.base import RouterError
from ..models import Router, SpeedTest, WanLink, WanOutage, WanSample, utcnow
from .settings_store import get_setting

log = logging.getLogger("hitprospot.wan")
TZ = ZoneInfo("America/Port-au-Prince")
MIN_INTERVAL = timedelta(seconds=20)
SATURATION = 0.9


def table_name(link: WanLink) -> str:
    return f"hps-wan{link.id}"


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def collect(db: Session, router: Router, drv, now: datetime | None = None) -> list[str]:
    """Prend une mesure de chaque lien du routeur. Retourne les liens saturés."""
    links = db.execute(select(WanLink).where(WanLink.router_id == router.id, WanLink.enabled.is_(True))
                       .order_by(WanLink.priority, WanLink.id)).scalars().all()
    if not links:
        return []
    now = now or utcnow()
    cfg = get_setting(db, "wan")
    stats = drv.interface_stats()
    try:
        tables = set(drv.routing_tables())
    except RouterError:
        tables = set()
    saturated: list[str] = []
    main_pinged = False
    for link in links:
        last = _aware(link.last_sample_at)
        if last and now - last < MIN_INTERVAL:
            continue
        st = stats.get(link.interface)
        running = bool(st and st["running"] and not st["disabled"])
        rx_bytes = tx_bytes = 0
        if st:
            if last and link.last_rx_bytes <= st["rx_bytes"] and link.last_tx_bytes <= st["tx_bytes"]:
                rx_bytes, tx_bytes = st["rx_bytes"] - link.last_rx_bytes, st["tx_bytes"] - link.last_tx_bytes
            elif last:  # compteurs remis à zéro (redémarrage du routeur)
                rx_bytes, tx_bytes = st["rx_bytes"], st["tx_bytes"]
            link.last_rx_bytes, link.last_tx_bytes = st["rx_bytes"], st["tx_bytes"]
        secs = (now - last).total_seconds() if last else 0
        rx_bps = int(rx_bytes * 8 / secs) if secs else 0
        tx_bps = int(tx_bytes * 8 / secs) if secs else 0

        ping = None
        rt = table_name(link) if table_name(link) in tables else ""
        if running and (rt or not main_pinged):
            try:
                ping = drv.ping(link.ping_target or "1.1.1.1", count=int(cfg.get("ping_count", 3)), routing_table=rt)
            except RouterError as e:
                log.info("ping %s/%s : %s", router.name, link.name, e)
            main_pinged = main_pinged or not rt
        up = running and (ping is None or ping["loss_pct"] < 100)

        if last:  # la 1re mesure sert de référence aux compteurs
            db.add(WanSample(link_id=link.id, ts=now, rx_bps=rx_bps, tx_bps=tx_bps, rx_bytes=rx_bytes, tx_bytes=tx_bytes,
                             latency_ms=ping["avg_ms"] if ping else None, loss_pct=ping["loss_pct"] if ping else None, up=up))
        link.rx_bps, link.tx_bps, link.last_sample_at, link.online = rx_bps, tx_bps, now, up
        # pas de mesure possible pour ce lien (pas de table de routage dédiée) : valeur inconnue
        link.latency_ms, link.loss_pct = (ping["avg_ms"], ping["loss_pct"]) if ping else (None, None)
        _track_outage(db, link, up, now, "interface coupée" if not running else "aucune réponse au ping")
        if up and link.capacity_down_mbps and rx_bps >= SATURATION * link.capacity_down_mbps * 1_000_000:
            saturated.append(link.name)
        elif up and link.capacity_up_mbps and tx_bps >= SATURATION * link.capacity_up_mbps * 1_000_000:
            saturated.append(link.name)
        retention = timedelta(days=int(cfg.get("retention_days", 30)))
        db.execute(delete(WanSample).where(WanSample.link_id == link.id, WanSample.ts < now - retention))
    router.stats = {**(router.stats or {}), "wan_saturated": saturated}
    db.commit()
    return saturated


def _track_outage(db: Session, link: WanLink, up: bool, now: datetime, reason: str) -> None:
    open_ = db.execute(select(WanOutage).where(WanOutage.link_id == link.id, WanOutage.ended_at.is_(None))
                       .order_by(WanOutage.id.desc()).limit(1)).scalar_one_or_none()
    if not up and not open_:
        db.add(WanOutage(link_id=link.id, started_at=now, reason=reason))
    elif up and open_:
        open_.ended_at = now


# --- Lecture pour le tableau de bord ---------------------------------------------------------
def series(db: Session, link_id: int, hours: int) -> list[dict]:
    """Courbes agrégées (≈ 120 points) sur la période."""
    since = utcnow() - timedelta(hours=hours)
    rows = db.execute(select(WanSample).where(WanSample.link_id == link_id, WanSample.ts >= since)
                      .order_by(WanSample.ts)).scalars().all()
    if not rows:
        return []
    bucket = max(60, hours * 3600 // 120)
    out: dict[int, dict] = {}
    for r in rows:
        k = int(_aware(r.ts).timestamp()) // bucket * bucket
        b = out.setdefault(k, {"n": 0, "rx": 0, "tx": 0, "lat": [], "loss": [], "down": 0})
        b["n"] += 1
        b["rx"] += r.rx_bps
        b["tx"] += r.tx_bps
        b["down"] += 0 if r.up else 1
        if r.latency_ms is not None:
            b["lat"].append(r.latency_ms)
        if r.loss_pct is not None:
            b["loss"].append(r.loss_pct)
    return [{"t": datetime.fromtimestamp(k, timezone.utc).isoformat(), "rx_bps": b["rx"] // b["n"], "tx_bps": b["tx"] // b["n"],
             "latency_ms": round(sum(b["lat"]) / len(b["lat"]), 1) if b["lat"] else None,
             "loss_pct": round(sum(b["loss"]) / len(b["loss"]), 1) if b["loss"] else None,
             "down": b["down"] > 0} for k, b in sorted(out.items())]


def availability(db: Session, link_id: int, since: datetime) -> float | None:
    total, up = db.execute(select(func.count(), func.coalesce(func.sum(case((WanSample.up.is_(True), 1), else_=0)), 0))
                           .where(WanSample.link_id == link_id, WanSample.ts >= since)).one()
    return round(100 * up / total, 2) if total else None


def usage_by_day(db: Session, link_id: int, days: int = 31) -> list[dict]:
    since = utcnow() - timedelta(days=days)
    per = defaultdict(lambda: [0, 0])
    for ts, rx, tx in db.execute(select(WanSample.ts, WanSample.rx_bytes, WanSample.tx_bytes)
                                 .where(WanSample.link_id == link_id, WanSample.ts >= since)).all():
        d = _aware(ts).astimezone(TZ).strftime("%Y-%m-%d")
        per[d][0] += rx
        per[d][1] += tx
    return [{"date": d, "rx_bytes": v[0], "tx_bytes": v[1]} for d, v in sorted(per.items())]


def outages(db: Session, link_ids: list[int], limit: int = 50) -> list[dict]:
    rows = db.execute(select(WanOutage).where(WanOutage.link_id.in_(link_ids)).order_by(WanOutage.id.desc())
                      .limit(limit)).scalars().all() if link_ids else []
    now = utcnow()
    return [{"id": o.id, "link_id": o.link_id, "started_at": o.started_at, "ended_at": o.ended_at, "reason": o.reason,
             "duration_s": int(((_aware(o.ended_at) or now) - _aware(o.started_at)).total_seconds())} for o in rows]


# --- Test de débit ---------------------------------------------------------------------------
def speed_test(db: Session, router: Router, drv, link: WanLink | None) -> SpeedTest:
    cfg = get_setting(db, "wan")
    t = SpeedTest(router_id=router.id, link_id=link.id if link else None)
    if link and link.capacity_down_mbps and link.rx_bps > 0.5 * link.capacity_down_mbps * 1_000_000:
        t.status, t.error = "skipped", "lien déjà chargé à plus de 50 % : test reporté pour ne pas gêner les clients"
    else:
        try:
            res = drv.download_test(cfg.get("speedtest_url"), timeout=float(cfg.get("speedtest_timeout", 60)))
            t.bytes, t.seconds = res["bytes"], res["seconds"]
            t.down_mbps = round(res["bytes"] * 8 / res["seconds"] / 1_000_000, 1) if res["bytes"] else None
            if not res["bytes"]:
                t.status, t.error = "failed", "aucune donnée reçue"
        except RouterError as e:
            t.status, t.error = "failed", str(e)[:300]
    db.add(t)
    db.commit()
    return t


# --- Détection et script multi-WAN --------------------------------------------------------
def detect(drv) -> list[dict]:
    """Liens candidats d'après les routes par défaut et les clients DHCP du routeur."""
    found: dict[str, dict] = {}
    for d in drv.dhcp_clients():
        if d["interface"]:
            found[d["interface"]] = {"interface": d["interface"], "gateway": d["gateway"], "source": "dhcp"}
    for r in drv.default_routes():
        iface = r["interface"] or ""
        if iface and iface not in found:
            found[iface] = {"interface": iface, "gateway": r["gateway"], "source": "route"}
    return list(found.values())


_NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,60}$")


def _ip(v: str) -> str:
    return str(ipaddress.ip_address(v.strip()))


def multiwan_script(links: list[WanLink], mode: str, lan_interface: str = "bridge-hotspot") -> str:
    """Génère le script RouterOS de secours (failover) ou de répartition (PCC) — à relire avant application.

    - Chaque lien a une route « récursive » via sa cible de ping : un Starlink dont l'antenne répond
      mais qui n'a plus Internet est bien détecté comme coupé (check-gateway=ping sur la cible).
    - Chaque lien a sa table de routage hps-wan<id> (utilisée aussi par la supervision par lien).
    - En répartition, les nouvelles connexions des clients sont réparties par PCC selon les poids ;
      une connexion reste sur le même lien (pas de coupure des sessions) et bascule si le lien tombe.
    - Le tunnel WireGuard vers le VPS et le trafic du routeur restent dans la table principale.
    """
    if mode not in ("failover", "balance"):
        raise ValueError("mode inconnu")
    links = [lk for lk in links if lk.enabled]
    if len(links) < 2:
        raise ValueError("Au moins deux liens WAN actifs sont nécessaires")
    targets = set()
    for lk in links:
        if not _NAME.match(lk.interface) or not lk.gateway:
            raise ValueError(f"Lien {lk.name} : interface ou passerelle manquante")
        _ip(lk.gateway)
        tgt = _ip(lk.ping_target or "1.1.1.1")
        if tgt in targets:
            raise ValueError("Chaque lien doit avoir une cible de ping différente (ex. 1.1.1.1, 8.8.8.8, 9.9.9.9)")
        targets.add(tgt)
    if not _NAME.match(lan_interface):
        raise ValueError("interface LAN invalide")
    ordered = sorted(links, key=lambda x: (x.priority, x.id))
    lines = [
        "# HitProSpot - multi-WAN (" + ("secours / failover" if mode == "failover" else "répartition de charge PCC") + ")",
        "# A coller dans Winbox > New Terminal, en Safe Mode (Ctrl+X) : en cas de perte d'accès, tout est annulé.",
        "# Pour chaque lien en DHCP (Starlink), la route par défaut automatique est désactivée :",
        "# la passerelle indiquée ci-dessous doit donc être stable (Starlink en mode bypass : 100.64.0.1).",
        "/ip route remove [find comment~\"^hps-wan\"]",
        "/ip firewall mangle remove [find comment~\"^hps-wan\"]",
    ]
    for lk in ordered:
        t = table_name(lk)
        lines.append(f":if ([:len [/routing table find name={t}]] = 0) do={{ /routing table add name={t} fib comment=\"hps-wan {lk.name}\" }}")
        lines.append(f":do {{ /ip dhcp-client set [find interface={lk.interface}] add-default-route=no }} on-error={{}}")
    for dist, lk in enumerate(ordered, start=1):
        tgt = _ip(lk.ping_target or "1.1.1.1")
        gw = _ip(lk.gateway)
        lines += [
            f"# --- {lk.name} ({lk.interface}) ---",
            f"/ip route add dst-address={tgt}/32 gateway={gw} scope=10 comment=\"hps-wan {lk.name} cible\"",
            f"/ip route add dst-address=0.0.0.0/0 gateway={tgt} target-scope=11 check-gateway=ping distance={dist} comment=\"hps-wan {lk.name} principal\"",
            f"/ip route add dst-address=0.0.0.0/0 gateway={tgt} target-scope=11 check-gateway=ping distance=1 routing-table={table_name(lk)} comment=\"hps-wan {lk.name} table\"",
        ]
        # secours dans la table du lien : les autres liens, par priorité
        for d2, other in enumerate([o for o in ordered if o.id != lk.id], start=2):
            lines.append(f"/ip route add dst-address=0.0.0.0/0 gateway={_ip(other.ping_target or '1.1.1.1')} target-scope=11 "
                         f"check-gateway=ping distance={d2} routing-table={table_name(lk)} comment=\"hps-wan {lk.name} secours\"")
    if mode == "balance":
        total = sum(max(1, lk.weight) for lk in ordered)
        lines += [
            "# --- Répartition PCC des connexions des clients ---",
            f"/ip firewall mangle add chain=prerouting in-interface={lan_interface} dst-address-type=local action=accept comment=\"hps-wan local\"",
            f"/ip firewall mangle add chain=prerouting in-interface={lan_interface} dst-address=10.0.0.0/8 action=accept comment=\"hps-wan prive\"",
            f"/ip firewall mangle add chain=prerouting in-interface={lan_interface} dst-address=172.16.0.0/12 action=accept comment=\"hps-wan prive\"",
            f"/ip firewall mangle add chain=prerouting in-interface={lan_interface} dst-address=192.168.0.0/16 action=accept comment=\"hps-wan prive\"",
        ]
        slot = 0
        for lk in ordered:
            for _ in range(max(1, lk.weight)):
                lines.append(f"/ip firewall mangle add chain=prerouting in-interface={lan_interface} connection-state=new "
                             f"connection-mark=no-mark per-connection-classifier=both-addresses-and-ports:{total}/{slot} "
                             f"action=mark-connection new-connection-mark={table_name(lk)} passthrough=yes comment=\"hps-wan {lk.name} pcc\"")
                slot += 1
        for lk in ordered:
            lines += [
                f"/ip firewall mangle add chain=prerouting in-interface={lk.interface} connection-mark=no-mark "
                f"action=mark-connection new-connection-mark={table_name(lk)} passthrough=yes comment=\"hps-wan {lk.name} entrant\"",
                f"/ip firewall mangle add chain=prerouting in-interface={lan_interface} connection-mark={table_name(lk)} "
                f"action=mark-routing new-routing-mark={table_name(lk)} passthrough=no comment=\"hps-wan {lk.name} routage\"",
            ]
        lines.append("# NAT : chaque lien doit avoir une règle masquerade (out-interface=<lien>).")
        for lk in ordered:
            lines.append(f":if ([:len [/ip firewall nat find chain=srcnat out-interface={lk.interface} action=masquerade]] = 0) do={{ "
                         f"/ip firewall nat add chain=srcnat out-interface={lk.interface} action=masquerade comment=\"hps-wan {lk.name}\" }}")
    lines.append(":log info \"HitProSpot: multi-WAN applique\"")
    return "\n".join(lines) + "\n"
