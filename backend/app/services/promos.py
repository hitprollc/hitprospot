"""Codes promo de l'achat en ligne."""
import re
from datetime import timezone
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..models import Payment, PaymentStatus, Plan, PromoCode, utcnow

CODE_RE = re.compile(r"^[A-Z0-9_-]{3,30}$")
MIN_AMOUNT = {"HTG": Decimal("1"), "USD": Decimal("0.50")}  # minimum accepté par les fournisseurs


class PromoError(ValueError):
    pass


def normalize(code: str) -> str:
    return re.sub(r"\s+", "", code or "").upper()[:30]


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def discount_for(promo: PromoCode, plan: Plan, currency: str) -> Decimal:
    price = Decimal(plan.price_htg if currency == "HTG" else plan.price_usd)
    if promo.percent:
        d = (price * promo.percent / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
    else:
        d = Decimal(promo.amount_htg if currency == "HTG" else promo.amount_usd)
    return min(d, price)


def check(db: Session, code: str, plan: Plan, currency: str, renewal: bool = False) -> tuple[PromoCode, Decimal]:
    """Vérifie un code promo pour cet achat ; renvoie (promo, rabais) ou lève PromoError (message client)."""
    promo = db.execute(select(PromoCode).where(PromoCode.code == normalize(code))).scalar_one_or_none()
    now = utcnow()
    if (not promo or not promo.is_active or (promo.starts_at and _aware(promo.starts_at) > now)
            or (promo.ends_at and _aware(promo.ends_at) < now)):
        raise PromoError("Code promo invalide ou expiré")
    if promo.max_uses and promo.uses >= promo.max_uses:
        raise PromoError("Code promo épuisé")
    if promo.plan_ids and plan.id not in promo.plan_ids:
        raise PromoError("Code promo non valable pour ce forfait")
    if renewal and not promo.renewals:
        raise PromoError("Code promo non valable pour un renouvellement")
    d = discount_for(promo, plan, currency)
    if d <= 0:
        raise PromoError(f"Code promo sans rabais en {currency}")
    price = Decimal(plan.price_htg if currency == "HTG" else plan.price_usd)
    if price - d < MIN_AMOUNT[currency]:
        # un paiement à 0 n'existe pas chez les fournisseurs : les codes gratuits se créent dans le tableau de bord
        raise PromoError("Rabais trop élevé pour un paiement en ligne")
    return promo, d


def count_use(db: Session, p: Payment) -> None:
    """Paiement confirmé : +1 utilisation (incrément atomique, dans la transaction de remise du code)."""
    if p.promo_id:
        db.execute(update(PromoCode).where(PromoCode.id == p.promo_id).values(uses=PromoCode.uses + 1))


def stats(db: Session) -> dict[int, dict]:
    rows = db.execute(select(Payment.promo_id, Payment.currency, func.count(), func.sum(Payment.discount),
                             func.sum(Payment.amount))
                      .where(Payment.promo_id.is_not(None), Payment.status == PaymentStatus.paid)
                      .group_by(Payment.promo_id, Payment.currency)).all()
    out: dict[int, dict] = {}
    for pid, cur, n, disc, amt in rows:
        o = out.setdefault(pid, {"discount_htg": 0.0, "discount_usd": 0.0, "revenue_htg": 0.0, "revenue_usd": 0.0})
        k = cur.lower()
        o[f"discount_{k}"] += float(disc or 0)
        o[f"revenue_{k}"] += float(amt or 0)
    return out
