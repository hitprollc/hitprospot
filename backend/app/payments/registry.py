from sqlalchemy.orm import Session

from ..config import get_settings

from ..services.settings_store import get_setting
from .base import PaymentProvider
from .demo import DemoProvider
from .moncash import MonCashProvider
from .natcash import NatCashProvider

PROVIDERS = {"moncash": MonCashProvider, "natcash": NatCashProvider, "demo": DemoProvider}


def get_provider(name: str) -> PaymentProvider | None:
    cls = PROVIDERS.get(name)
    return cls() if cls else None


def enabled_providers(db: Session) -> list[str]:
    cfg = get_setting(db, "payments")
    out = []
    for name in PROVIDERS:
        if name == "demo" and not get_settings().demo_mode:
            continue  # le paiement simulé n'est JAMAIS disponible hors mode démo
        if cfg.get(f"{name}_enabled") and get_provider(name).is_configured():
            out.append(name)
    return out
