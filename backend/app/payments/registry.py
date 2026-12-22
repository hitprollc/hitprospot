from sqlalchemy.orm import Session

from ..config import get_settings
from ..services import integrations
from ..services.settings_store import get_setting
from .base import PaymentProvider
from .cashapp import CashAppProvider
from .demo import DemoProvider
from .moncash import MonCashProvider
from .natcash import NatCashProvider
from .paypal import PayPalProvider
from .stripe import StripeProvider
from .zelle import ZelleProvider

PROVIDERS = {
    "moncash": MonCashProvider,
    "natcash": NatCashProvider,
    "stripe": StripeProvider,
    "paypal": PayPalProvider,
    "cashapp": CashAppProvider,
    "zelle": ZelleProvider,
    "demo": DemoProvider,
}


def get_provider(name: str, db: Session) -> PaymentProvider | None:
    """Instancie un fournisseur avec sa configuration (tableau de bord, sinon .env)."""
    cls = PROVIDERS.get(name)
    if not cls:
        return None
    cfg = integrations.get(db, "general") if name == "demo" else integrations.get(db, name)
    return cls(cfg)


def enabled_providers(db: Session) -> list[str]:
    cfg = get_setting(db, "payments")
    out = []
    for name in PROVIDERS:
        if name == "demo" and not get_settings().demo_mode:
            continue  # le paiement simulé n'est JAMAIS disponible hors mode démo
        prov = get_provider(name, db)
        if cfg.get(f"{name}_enabled") and prov.operational and prov.is_configured():
            out.append(name)
    return out
