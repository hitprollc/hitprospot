import logging

from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import AuditLog, Router, RouterDriver
from ..security import decrypt_secret
from .base import RouterDriverBase, RouterError
from .demo import DemoDriver
from .routeros import RouterOSDriver, fetch_peer_certificate

log = logging.getLogger("hitprospot.router")


def pin_certificate(db: Session, router: Router) -> str:
    """Épingle le certificat présenté par le routeur (1re connexion, à travers le tunnel)."""
    pem, fp = fetch_peer_certificate(router.host, router.port, get_settings().router_timeout_seconds)
    router.tls_cert_pem, router.tls_fingerprint = pem, fp
    db.add(AuditLog(action="tls_pinned", entity="router", entity_id=str(router.id), details={"sha256": fp}))
    db.commit()
    log.info("routeur %s : certificat épinglé sha256=%s", router.name, fp)
    return fp


def get_driver(db: Session, router: Router) -> RouterDriverBase:
    if router.driver == RouterDriver.demo:
        return DemoDriver(db, router.id, router.name)
    s = get_settings()
    if not router.host:
        raise RouterError("adresse du routeur non définie (IP WireGuard ou IP locale)")
    if not router.use_tls and s.is_production and not s.allow_insecure_http:
        raise RouterError("API RouterOS sans TLS refusée en production : activez HTTPS (www-ssl) sur le routeur")
    if router.use_tls and not router.tls_cert_pem:
        pin_certificate(db, router)
    return RouterOSDriver(
        host=router.host,
        port=router.port,
        username=router.api_username,
        password=decrypt_secret(router.api_password_enc),
        use_tls=router.use_tls,
        timeout=s.router_timeout_seconds,
        pinned_pem=router.tls_cert_pem,
    )
