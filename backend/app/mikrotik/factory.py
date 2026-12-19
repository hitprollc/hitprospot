from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Router, RouterDriver
from ..security import decrypt_secret
from .base import RouterDriverBase, RouterError
from .demo import DemoDriver
from .routeros import RouterOSDriver


def get_driver(db: Session, router: Router) -> RouterDriverBase:
    if router.driver == RouterDriver.demo:
        return DemoDriver(db, router.id, router.name)
    if not router.host:
        raise RouterError("adresse du routeur non définie (IP WireGuard)")
    return RouterOSDriver(
        host=router.host,
        port=router.port,
        username=router.api_username,
        password=decrypt_secret(router.api_password_enc),
        use_tls=router.use_tls,
        timeout=get_settings().router_timeout_seconds,
    )
