"""Gestion WireGuard : clés, adresses IP des routeurs, fichier de pairs pour le VPS.

Le backend écrit HPS_WG_PEERS_FILE ; sur l'hôte, l'unité systemd `hps-wg-sync.path`
détecte la modification et applique la config avec `wg syncconf` (voir deploy/).
"""
from __future__ import annotations

import base64
import ipaddress
import os
import tempfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Router


def generate_keypair() -> tuple[str, str]:
    priv = X25519PrivateKey.generate()
    priv_b = priv.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    pub_b = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(priv_b).decode(), base64.b64encode(pub_b).decode()


def allocate_ip(db: Session) -> str:
    s = get_settings()
    net = ipaddress.ip_network(s.wg_network)
    used = {r for (r,) in db.execute(select(Router.wg_ip)).all() if r}
    used.add(s.wg_server_ip)
    for host in net.hosts():
        ip = str(host)
        if ip not in used:
            return ip
    raise RuntimeError("plus d'adresse WireGuard disponible dans " + s.wg_network)


def render_peers(db: Session) -> str:
    lines = ["# Généré par HitProSpot - ne pas modifier à la main\n"]
    for r in db.execute(select(Router).where(Router.wg_public_key != "", Router.wg_ip.is_not(None), Router.access == "wireguard")).scalars():
        lines.append(f"[Peer]\n# {r.name} (id {r.id})\nPublicKey = {r.wg_public_key}\nAllowedIPs = {r.wg_ip}/32\n")
    return "\n".join(lines)


def write_peers_file(db: Session) -> str | None:
    """Écrit le fichier de pairs. Retourne le chemin, ou None si le dossier n'existe pas (dev)."""
    path = get_settings().wg_peers_file
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        return None
    content = render_peers(db)
    fd, tmp = tempfile.mkstemp(dir=folder)
    with os.fdopen(fd, "w") as f:
        f.write(content)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return path
