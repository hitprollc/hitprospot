import ipaddress
import secrets

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import admin_only, staff
from ..mikrotik.base import RouterError
from ..mikrotik.factory import get_driver
from ..mikrotik.scripts import hotspot_setup_script, provisioning_script, provisioning_script_lan
from ..mikrotik.security import audit_router, security_script
from ..models import Plan, Router, RouterDriver, User
from ..schemas import HotspotScriptIn, RouterIn, RouterOut, SecurityScriptIn
from ..security import decrypt_secret, encrypt_secret
from ..services import deploy, integrations, wireguard
from ..services.audit import audit
from ..services.sync import sync_router
from ..services.vouchers import sync_plan_to_router

router = APIRouter(prefix="/api/routers", tags=["routers"])


def _get(db: Session, router_id: int) -> Router:
    r = db.get(Router, router_id)
    if not r:
        raise HTTPException(404, "Routeur introuvable")
    return r


def _check_access(data: RouterIn, current: str | None = None) -> str:
    access = data.access or current or deploy.default_access()
    if data.driver == RouterDriver.routeros and access == "lan":
        try:
            data.host = deploy.check_lan_host(data.host)
        except ValueError as e:
            raise HTTPException(422, str(e))
    return access


def _check_tls(data: RouterIn) -> None:
    s = get_settings()
    if data.driver == RouterDriver.routeros and not data.use_tls and s.is_production and not s.allow_insecure_http:
        raise HTTPException(422, "En production, l'API RouterOS doit utiliser HTTPS (www-ssl)")


@router.get("", response_model=list[RouterOut])
def list_routers(db: Session = Depends(get_db), _: User = Depends(staff)):
    return db.execute(select(Router).order_by(Router.name)).scalars().all()


@router.get("/{router_id}", response_model=RouterOut)
def get_router(router_id: int, db: Session = Depends(get_db), _: User = Depends(staff)):
    return _get(db, router_id)


@router.post("", response_model=RouterOut, status_code=201)
def create_router(data: RouterIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    _check_tls(data)
    access = _check_access(data)
    r = Router(**data.model_dump(exclude={"api_password", "access"}), access=access)
    r.api_password_enc = encrypt_secret(data.api_password or secrets.token_urlsafe(18))
    if data.driver == RouterDriver.routeros and access == "wireguard":
        priv, pub = wireguard.generate_keypair()
        r.wg_private_key_enc, r.wg_public_key = encrypt_secret(priv), pub
        r.wg_ip = wireguard.allocate_ip(db)
        if not r.host:
            r.host = r.wg_ip
    db.add(r)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Ce nom de routeur existe déjà")
    audit(db, me, "create", "router", r.id, name=r.name)
    db.commit()
    wireguard.write_peers_file(db)
    if r.driver == RouterDriver.demo:
        for p in db.execute(select(Plan).where(Plan.is_active.is_(True))).scalars():
            sync_plan_to_router(db, p, r)
    return r


@router.put("/{router_id}", response_model=RouterOut)
def update_router(router_id: int, data: RouterIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    r = _get(db, router_id)
    _check_tls(data)
    r.access = _check_access(data, r.access)
    old = (r.host, r.port)
    for k, v in data.model_dump(exclude={"api_password", "driver", "access"}).items():
        setattr(r, k, v)
    if r.driver == RouterDriver.routeros and r.access == "wireguard" and not r.wg_ip:
        priv, pub = wireguard.generate_keypair()
        r.wg_private_key_enc, r.wg_public_key = encrypt_secret(priv), pub
        r.wg_ip = wireguard.allocate_ip(db)
    if not r.host and r.wg_ip:
        r.host = r.wg_ip
    if (r.host, r.port) != old:  # autre équipement : nouveau certificat à épingler
        r.tls_cert_pem, r.tls_fingerprint = "", ""
    if data.api_password:
        r.api_password_enc = encrypt_secret(data.api_password)
    audit(db, me, "update", "router", r.id)
    db.commit()
    return r


@router.delete("/{router_id}", status_code=204)
def delete_router(router_id: int, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    r = _get(db, router_id)
    db.delete(r)
    audit(db, me, "delete", "router", router_id, name=r.name)
    db.commit()
    wireguard.write_peers_file(db)


@router.post("/{router_id}/test")
def test_router(router_id: int, db: Session = Depends(get_db), _: User = Depends(staff)):
    r = _get(db, router_id)
    try:
        drv = get_driver(db, r)
        info = drv.system_info()
        clock = drv.clock()
        drv.close()
        return {"ok": True, "info": info, "clock": clock}
    except RouterError as e:
        return {"ok": False, "error": str(e)}


@router.post("/{router_id}/sync")
def sync_now(router_id: int, db: Session = Depends(get_db), _: User = Depends(staff)):
    return sync_router(db, _get(db, router_id))


@router.post("/{router_id}/sync-plans")
def sync_plans(router_id: int, db: Session = Depends(get_db), _: User = Depends(staff)):
    r = _get(db, router_id)
    out = {}
    for p in db.execute(select(Plan).where(Plan.is_active.is_(True))).scalars():
        try:
            sync_plan_to_router(db, p, r)
            out[p.code] = None
        except RouterError as e:
            out[p.code] = str(e)
    return {"results": out}


@router.get("/{router_id}/provisioning.rsc", response_class=PlainTextResponse)
def provisioning(router_id: int, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    r = _get(db, router_id)
    if r.driver != RouterDriver.routeros:
        raise HTTPException(400, "Le routeur de démonstration n'a pas besoin de provisionnement")
    s = get_settings()
    if r.access == "lan":
        server_ip = deploy.local_server_ip(db)
        if not server_ip:
            raise HTTPException(400, "Mode local : indiquez l'IP du mini-PC (HPS_LOCAL_SERVER_IP ou URL publique http://IP)")
        audit(db, me, "provisioning_download", "router", r.id)
        db.commit()
        return provisioning_script_lan(router_name=r.name, server_ip=server_ip, api_username=r.api_username,
                                       api_password=decrypt_secret(r.api_password_enc), timezone=r.timezone)
    wg = integrations.get(db, "wireguard")
    if not wg["server_public_key"] or not wg["endpoint"]:
        raise HTTPException(400, "WireGuard : renseignez la clé publique et l'adresse du VPS dans Intégrations")
    audit(db, me, "provisioning_download", "router", r.id)
    db.commit()
    return provisioning_script(
        router_name=r.name,
        router_wg_private_key=decrypt_secret(r.wg_private_key_enc),
        router_wg_ip=r.wg_ip,
        wg_prefix=ipaddress.ip_network(s.wg_network).prefixlen,
        server_public_key=wg["server_public_key"],
        server_endpoint=wg["endpoint"],
        server_port=wg["port"],
        server_wg_ip=s.wg_server_ip,
        wg_network=s.wg_network,
        api_username=r.api_username,
        api_password=decrypt_secret(r.api_password_enc),
        timezone=r.timezone,
    )


@router.post("/{router_id}/hotspot.rsc", response_class=PlainTextResponse)
def hotspot_script(router_id: int, data: HotspotScriptIn, db: Session = Depends(get_db), _: User = Depends(admin_only)):
    r = _get(db, router_id)
    host = deploy.public_host(db)
    return hotspot_setup_script(
        lan_interface=data.lan_interface,
        wan_interface=data.wan_interface,
        network_cidr=data.network_cidr,
        gateway_ip=data.gateway_ip,
        pool_range=data.pool_range,
        dns_name=r.hotspot_dns_name,
        server_name=r.hotspot_server,
        walled_garden_host=host,
    )


@router.post("/{router_id}/push-portal")
def push_portal(router_id: int, db: Session = Depends(get_db), _: User = Depends(staff)):
    """Le routeur télécharge lui-même les pages du portail depuis le VPS (/tool fetch)."""
    r = _get(db, router_id)
    base = integrations.public_url(db)
    done, errors = [], []
    try:
        drv = get_driver(db, r)
        for page in ("login.html", "alogin.html", "status.html", "logout.html", "error.html"):
            try:
                drv.fetch_file(f"{base}/portal/{r.id}/{page}", f"hotspot/{page}")
                done.append(page)
            except RouterError as e:
                errors.append(f"{page}: {e}")
        drv.close()
    except RouterError as e:
        errors.append(str(e))
    return {"pushed": done, "errors": errors}


@router.post("/{router_id}/tls-reset", response_model=RouterOut)
def tls_reset(router_id: int, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    """Oublie le certificat épinglé (certificat du routeur régénéré) ; le suivant sera épinglé."""
    r = _get(db, router_id)
    audit(db, me, "tls_reset", "router", r.id, old_sha256=r.tls_fingerprint)
    r.tls_cert_pem, r.tls_fingerprint = "", ""
    db.commit()
    return r


@router.get("/{router_id}/security-audit")
def security_audit(router_id: int, db: Session = Depends(get_db), _: User = Depends(admin_only)):
    r = _get(db, router_id)
    if r.driver == RouterDriver.demo:
        raise HTTPException(400, "Audit indisponible sur un routeur simulé : il lit la configuration d'un vrai MikroTik")
    try:
        drv = get_driver(db, r)
        try:
            return {"router": r.name, "checks": audit_router(drv)}
        finally:
            drv.close()
    except RouterError as e:
        raise HTTPException(502, f"Routeur : {e}")


@router.post("/{router_id}/security-script", response_class=PlainTextResponse)
def security_script_ep(router_id: int, data: SecurityScriptIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    r = _get(db, router_id)
    audit(db, me, "security_script", "router", r.id)
    db.commit()
    params = data.model_dump()
    if r.access == "lan" and not params["portal_ip"]:
        params["portal_ip"] = deploy.local_server_ip(db)
    return security_script(**params)
