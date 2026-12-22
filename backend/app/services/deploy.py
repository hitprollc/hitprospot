"""Mode de déploiement (module 9).

* cloud : HitProSpot sur un VPS, chaque MikroTik relié par un tunnel WireGuard (CGNAT Starlink).
* local : HitProSpot sur un mini-PC branché au réseau d'administration du MikroTik ; pas de VPS
  ni de WireGuard, l'API REST du routeur n'est ouverte qu'à l'IP du mini-PC.

Dans les deux cas l'expiration des codes reste assurée par les scripts du MikroTik
(hps-start / hps-expire / hps-guard) même si HitProSpot est éteint.
"""
from __future__ import annotations

import ipaddress

from sqlalchemy.orm import Session

from ..config import get_settings
from . import integrations


def mode() -> str:
    return "local" if get_settings().deploy_mode.strip().lower() == "local" else "cloud"


def default_access() -> str:
    return "lan" if mode() == "local" else "wireguard"


def _ipv4(v: str) -> str:
    try:
        return str(ipaddress.IPv4Address(v.strip()))
    except (ValueError, AttributeError):
        return ""


def public_host(db: Session) -> str:
    return integrations.public_url(db).split("://", 1)[-1].split("/")[0].split(":")[0]


def local_server_ip(db: Session) -> str:
    """IP LAN du serveur HitProSpot vue par le MikroTik (HPS_LOCAL_SERVER_IP, sinon l'URL publique si c'est une IP)."""
    return _ipv4(get_settings().local_server_ip) or _ipv4(public_host(db))


def check_lan_host(host: str) -> str:
    """Adresse d'un MikroTik joint directement : IPv4 privée (le réseau local)."""
    ip = _ipv4(host)
    if not ip:
        raise ValueError("accès local : indiquez l'adresse IPv4 locale du MikroTik (ex. 192.168.88.1)")
    if not ipaddress.IPv4Address(ip).is_private:
        raise ValueError("accès local : l'adresse doit être privée (réseau local), jamais une IP publique")
    return ip
