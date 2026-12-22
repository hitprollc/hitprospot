"""Durcissement du MikroTik : script de protection des clients et audit de configuration.

Le script est GÉNÉRÉ pour être relu puis collé dans le terminal du routeur (comme le script
de provisionnement) : appliquer à distance des règles de pare-feu à travers le tunnel risque de
couper l'accès d'administration en cas d'erreur.
"""
from __future__ import annotations

import re

from .base import RouterDriverBase, RouterError

PRIVATE_NETWORKS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16"]
MIN_VERSION = (7, 12)  # :timestamp / :tonsec utilisés par les scripts d'expiration


def security_script(
    *,
    lan_interface: str,
    isolate: bool = True,
    block_management: bool = True,
    block_ipv6: bool = True,
    disable_fasttrack: bool = True,
    ttl_detect: bool = True,
    ttl_enforce: bool = False,
    conn_limit: int = 300,
    mgmt_networks: str = "",
    portal_ip: str = "",
) -> str:
    lan = lan_interface
    out = [
        "# ==========================================================",
        f"# HitProSpot - protection des clients du hotspot ({lan})",
        "# Relisez avant de coller dans Winbox > New Terminal. Compatible TP-Link EAP225 en mode pont.",
        "# Les regles sont marquees \"HitProSpot\" : relancer le script les remplace.",
        "# ==========================================================",
        '/ip firewall filter remove [find comment~"^HitProSpot:"]',
        '/ip firewall mangle remove [find comment~"^HitProSpot:"]',
        "/ip firewall address-list remove [find list=hps-private]",
    ]
    out += [f'/ip firewall address-list add list=hps-private address={n} comment="HitProSpot"' for n in PRIVATE_NETWORKS]
    if isolate:
        out += [
            "",
            "# 1. Isolation : les clients n'atteignent ni les autres clients routes, ni les reseaux prives",
            "#    (LAN d'administration, antenne Starlink 192.168.100.1, tunnel WireGuard, CGNAT).",
            f'/ip firewall filter add chain=forward in-interface={lan} dst-address-list=hps-private action=drop comment="HitProSpot: clients vers reseaux prives" place-before=0',
            "#    Isolation entre clients d'un meme point d'acces : a activer SUR LE TP-LINK EAP225",
            "#    (SSID : option Guest Network / isolation des clients selon le firmware). Le MikroTik ne voit pas",
            "#    ce trafic (il reste dans le point d'acces). Plusieurs AP sur un bridge : isolez les ports avec",
            "#    /interface bridge port set [find interface=<port AP>] horizon=1",
        ]
        if portal_ip:  # ajoutée APRÈS le blocage : place-before=0 la place donc au-dessus
            out += [
                f"#    Mode local : exception pour le portail du mini-PC HitProSpot ({portal_ip}, HTTP uniquement)",
                f'/ip firewall filter add chain=forward in-interface={lan} dst-address={portal_ip} protocol=tcp dst-port=80 action=accept comment="HitProSpot: portail local" place-before=0',
            ]
    if block_management:
        out += [
            "",
            "# 2. Interfaces de gestion interdites depuis le reseau des clients (Winbox, SSH, API, FTP, Telnet)",
            f'/ip firewall filter add chain=input in-interface={lan} protocol=tcp dst-port=21,22,23,8291,8728,8729 action=drop comment="HitProSpot: gestion interdite aux clients" place-before=0',
            f'/ip firewall filter add chain=input in-interface={lan} protocol=udp dst-port=20561 action=drop comment="HitProSpot: MAC-Winbox/MNDP" place-before=0',
            "/tool mac-server set allowed-interface-list=none",
            "/tool mac-server mac-winbox set allowed-interface-list=none",
            "/ip service set telnet disabled=yes",
            "/ip service set ftp disabled=yes",
        ]
        if mgmt_networks:
            out += [f"/ip service set {svc} address={mgmt_networks}" for svc in ("winbox", "ssh")]
    if block_ipv6:
        out += [
            "",
            "# 3. IPv6 : le hotspot est IPv4 uniquement. Sans ces regles, un client IPv6 (Starlink fournit",
            "#    de l'IPv6) contournerait le portail captif.",
            ":do {",
            f'  /ipv6 firewall filter remove [find comment~"^HitProSpot:"]',
            f'  /ipv6 firewall filter add chain=forward in-interface={lan} action=drop comment="HitProSpot: IPv6 interdit (contournement portail)" place-before=0',
            f'  /ipv6 firewall filter add chain=forward out-interface={lan} action=drop comment="HitProSpot: IPv6 interdit (contournement portail)" place-before=0',
            f"  /ipv6 nd set [find interface={lan}] disabled=yes",
            f"  /ipv6 address remove [find interface={lan} !dynamic]",
            '} on-error={ :put "IPv6 inactif sur ce routeur : rien a faire" }',
        ]
    if disable_fasttrack:
        out += [
            "",
            "# 4. FastTrack contourne les files de debit (rate-limit) et la comptabilite du hotspot : desactive.",
            "/ip firewall filter disable [find action=fasttrack-connection]",
        ]
    if conn_limit:
        out += [
            "",
            "# 5. Abus : limite de connexions TCP simultanees par client (P2P, scans)",
            f'/ip firewall filter add chain=forward in-interface={lan} protocol=tcp tcp-flags=syn connection-limit={int(conn_limit)},32 action=drop comment="HitProSpot: limite de connexions par client"',
        ]
    if ttl_detect:
        out += [
            "",
            "# 6. Detection du partage de connexion (point d'acces mobile, routeur secondaire) : un paquet",
            "#    arrivant avec un TTL de 63/127 a traverse un appareil intermediaire. Detection PROBABLE,",
            "#    pas une preuve : HitProSpot la journalise (Securite), sans bloquer automatiquement.",
            f'/ip firewall mangle add chain=prerouting in-interface={lan} ttl=equal:63 action=add-src-to-address-list address-list=hps-tethering address-list-timeout=1h comment="HitProSpot: detection partage TTL 63"',
            f'/ip firewall mangle add chain=prerouting in-interface={lan} ttl=equal:127 action=add-src-to-address-list address-list=hps-tethering address-list-timeout=1h comment="HitProSpot: detection partage TTL 127"',
        ]
    if ttl_enforce:
        out += [
            "",
            "# 7. Limitation du partage : les paquets envoyes aux clients ont un TTL de 1, un appareil qui",
            "#    repartage la connexion ne peut plus les retransmettre. Peut gener certains usages (VPN).",
            f'/ip firewall mangle add chain=postrouting out-interface={lan} action=change-ttl new-ttl=set:1 passthrough=yes comment="HitProSpot: TTL=1 anti-partage"',
        ]
    out += ["", ':put "HitProSpot: protection appliquee. Lancez l\'audit de securite depuis le tableau de bord."']
    return "\n".join(out) + "\n"


def _version(v: str) -> tuple[int, int]:
    m = re.match(r"(\d+)\.(\d+)", v or "")
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def _safe(drv: RouterDriverBase, path: str):
    try:
        return drv.read(path)
    except RouterError:
        return None


def audit_router(drv: RouterDriverBase) -> list[dict]:
    """Contrôle la configuration de sécurité réelle du routeur (lecture seule)."""
    checks: list[dict] = []

    def add(cid: str, ok: bool | None, severity: str, title: str, detail: str = ""):
        checks.append({"id": cid, "ok": ok, "severity": severity, "title": title, "detail": detail})

    res = _safe(drv, "/system/resource") or {}
    ver = res.get("version", "") if isinstance(res, dict) else ""
    add("version", _version(ver) >= MIN_VERSION, "critical", f"RouterOS {ver or '?'} (7.12 minimum requis)",
        "Les scripts d'expiration autonome utilisent :timestamp (RouterOS 7.12+). Mettez à jour : /system package update install")

    ntp = _safe(drv, "/system/ntp/client")
    st = ntp.get("status", "") if isinstance(ntp, dict) else ""
    add("ntp", st == "synchronized", "critical", f"Heure synchronisée par NTP ({st or 'inconnu'})",
        "Sans heure fiable, l'expiration des codes est différée (le hAP ax² n'a pas de pile d'horloge).")

    scripts = {s.get("name") for s in (_safe(drv, "/system/script") or [])}
    missing = {"hps-start", "hps-expire", "hps-guard"} - scripts
    sched = {s.get("name") for s in (_safe(drv, "/system/scheduler") or [])}
    problems = sorted(missing) + ([] if "hps-guard" in sched else ["scheduler hps-guard"])
    add("scripts", not problems, "critical", "Scripts d'expiration autonome installés",
        f"Manquants : {', '.join(problems)} (synchronisez le routeur)" if problems else "")

    filters = _safe(drv, "/ip/firewall/filter") or []
    fast = [f for f in filters if f.get("action") == "fasttrack-connection" and f.get("disabled") != "true"]
    add("fasttrack", not fast, "high", "FastTrack désactivé",
        "Une règle FastTrack active contourne les limitations de débit du hotspot." if fast else "")
    iso = any(str(f.get("comment", "")).startswith("HitProSpot: clients vers") and f.get("disabled") != "true" for f in filters)
    add("isolation", iso, "high", "Clients isolés des réseaux privés (antenne Starlink, LAN, VPN)",
        "" if iso else "Appliquez le script de protection.")
    mgmt = any(str(f.get("comment", "")).startswith("HitProSpot: gestion interdite") for f in filters)
    add("management", mgmt, "high", "Ports de gestion fermés côté clients", "" if mgmt else "Appliquez le script de protection.")

    v6addr = _safe(drv, "/ipv6/address")
    if v6addr is None:
        add("ipv6", True, "high", "IPv6 inactif (aucun contournement IPv6 possible)")
    else:
        v6f = _safe(drv, "/ipv6/firewall/filter") or []
        blocked = any(str(f.get("comment", "")).startswith("HitProSpot: IPv6") for f in v6f)
        global_addr = [a for a in v6addr if not str(a.get("address", "")).lower().startswith("fe80")]
        add("ipv6", blocked or not global_addr, "critical", "IPv6 bloqué pour les clients du hotspot",
            "" if blocked or not global_addr else "Le routeur a de l'IPv6 : les clients peuvent contourner le portail.")

    services = _safe(drv, "/ip/service") or []
    open_svc = [s.get("name") for s in services if s.get("disabled") != "true"
                and s.get("name") in ("telnet", "ftp", "api", "www") and not s.get("address")]
    add("services", not open_svc, "medium", "Services d'administration non chiffrés fermés ou restreints",
        f"Ouverts sans restriction d'adresse : {', '.join(open_svc)}" if open_svc else "")
    ssl = next((s for s in services if s.get("name") == "www-ssl"), None)
    if ssl:
        add("api", bool(ssl.get("address")), "high", "API REST (www-ssl) limitée au tunnel / réseau d'administration",
            "" if ssl.get("address") else "www-ssl accepte toutes les adresses.")

    bindings = _safe(drv, "/ip/hotspot/ip-binding") or []
    bypass = [b.get("mac-address") or b.get("address") for b in bindings if b.get("type") == "bypassed" and b.get("disabled") != "true"]
    add("bypass", not bypass, "medium", "Aucun appareil exempté du portail (ip-binding bypassed)",
        f"Exemptés : {', '.join(x for x in bypass if x)}" if bypass else "")

    mac = _safe(drv, "/tool/mac-server/mac-winbox")
    if isinstance(mac, dict):
        lst = mac.get("allowed-interface-list", "")
        add("macwinbox", lst in ("none", "LAN"), "medium", f"MAC-Winbox limité ({lst or '?'})",
            "" if lst in ("none", "LAN") else "MAC-Winbox accessible depuis toutes les interfaces.")
    return checks
