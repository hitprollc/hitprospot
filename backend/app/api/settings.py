from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import admin_only, any_user
from ..models import User
from ..payments.registry import PROVIDERS, get_provider
from ..services import deploy, integrations
from ..services.audit import audit
from ..services.settings_store import DEFAULTS, all_settings, set_setting

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("")
def read_settings(db: Session = Depends(get_db), _: User = Depends(any_user)):
    s = get_settings()
    wg = integrations.get(db, "wireguard")
    return {
        **all_settings(db),
        "system": {
            "demo_mode": s.demo_mode,
            "deploy_mode": deploy.mode(),
            "local_server_ip": deploy.local_server_ip(db),
            "public_url": integrations.public_url(db),
            "wg_configured": bool(wg["server_public_key"] and wg["endpoint"]),
            "wg_endpoint": wg["endpoint"],
            "wg_network": s.wg_network,
            "providers": {n: get_provider(n, db).is_configured() for n in PROVIDERS},
            "providers_operational": {n: get_provider(n, db).operational for n in PROVIDERS},
        },
    }


@router.put("/{key}")
def write_setting(key: str, value: dict = Body(...), db: Session = Depends(get_db), me: User = Depends(admin_only)):
    if key == "bandwidth":  # reflète l'état réel du routeur : modifié uniquement par /api/bandwidth
        raise HTTPException(400, "Réglage géré depuis la page Bande passante")
    if key not in DEFAULTS:
        raise HTTPException(404, "Paramètre inconnu")
    if key == "client_app":
        from ..services.client_app import validate_settings

        try:
            value = validate_settings(value)
        except ValueError as e:
            raise HTTPException(422, str(e))
    if key == "roaming":
        value = {"enabled": bool(value.get("enabled"))}
    audit(db, me, "settings", "setting", key)
    return set_setting(db, key, value)
