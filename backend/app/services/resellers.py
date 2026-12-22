"""Revendeurs : permissions, commissions par forfait, portefeuille prépayé et solde dû.

Deux modes de facturation :
- postpaid (par défaut, comportement historique) : à chaque vente, le solde dû augmente de
  (prix - commission) ; l'administrateur encaisse et enregistre un règlement.
- prepaid : le revendeur recharge son portefeuille ; à la création des codes, le portefeuille
  est débité de (prix - commission) par code. La vente ne crée alors aucune dette.
Chaque mouvement est tracé dans reseller_transactions (historique, solde après opération).
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Plan, Reseller, ResellerTransaction, Router, User, Voucher

DEFAULT_PERMISSIONS = {
    "generate": True,  # générer des lots de codes
    "sell": True,  # vente rapide d'un code à l'unité
    "renew": False,  # renouveler un code existant
    "view_sessions": False,  # voir ses clients connectés
    "max_batch": 100,  # quantité max par lot
    "plan_ids": [],  # forfaits autorisés ([] = tous les forfaits actifs)
    "router_ids": [],  # routeurs autorisés ([] = tous)
}
CENT = Decimal("0.01")


def permissions(r: Reseller) -> dict:
    return {**DEFAULT_PERMISSIONS, **(r.permissions or {})}


def commission_percent(r: Reseller, plan_id: int | None) -> Decimal:
    custom = (r.plan_commissions or {}).get(str(plan_id)) if plan_id else None
    return Decimal(str(custom)) if custom not in (None, "") else Decimal(r.commission_percent)


def commission_amount(r: Reseller, plan_id: int | None, price_htg: Decimal) -> Decimal:
    return (Decimal(price_htg) * commission_percent(r, plan_id) / 100).quantize(CENT)


def allowed_plan(r: Reseller, plan: Plan) -> bool:
    ids = permissions(r)["plan_ids"]
    return plan.is_active and (not ids or plan.id in ids)


def allowed_router(r: Reseller, router: Router) -> bool:
    ids = permissions(r)["router_ids"]
    return router.is_enabled and (not ids or router.id in ids)


def _locked(db: Session, reseller_id: int) -> Reseller:
    """Relit le revendeur avec verrou de ligne (opérations concurrentes sur le portefeuille)."""
    return db.execute(select(Reseller).where(Reseller.id == reseller_id).with_for_update()
                      .execution_options(populate_existing=True)).scalar_one()


def _tx(db: Session, r: Reseller, kind: str, account: str, amount: Decimal, *, user: User | None = None,
        commission: Decimal = Decimal("0"), voucher_id: int | None = None, batch_id: int | None = None,
        note: str = "") -> ResellerTransaction:
    t = ResellerTransaction(
        reseller_id=r.id, kind=kind, account=account, amount_htg=Decimal(amount).quantize(CENT),
        commission_htg=Decimal(commission).quantize(CENT), wallet_after=r.wallet_htg, balance_after=r.balance_htg,
        voucher_id=voucher_id, batch_id=batch_id, user_id=user.id if user else None, note=note[:255],
    )
    db.add(t)
    return t


def unit_cost(r: Reseller, plan: Plan) -> Decimal:
    """Ce que paie le revendeur pour un code (prix public - sa commission)."""
    return Decimal(plan.price_htg) - commission_amount(r, plan.id, plan.price_htg)


def charge_purchase(db: Session, reseller: Reseller, plan: Plan, vouchers: list[Voucher], user: User | None,
                    batch_id: int | None = None) -> Decimal:
    """Revendeur prépayé : débite le portefeuille pour des codes créés (dans la transaction courante).

    Lève ValueError si le portefeuille (+ crédit autorisé) est insuffisant.
    """
    r = _locked(db, reseller.id)
    if r.billing_mode != "prepaid" or not vouchers:
        return Decimal("0")
    cost = (unit_cost(r, plan) * len(vouchers)).quantize(CENT)
    available = Decimal(r.wallet_htg) + Decimal(r.credit_limit_htg)
    if cost > available:
        raise ValueError(f"Solde du portefeuille insuffisant : {available:.2f} HTG disponibles, {cost:.2f} HTG requis")
    r.wallet_htg = Decimal(r.wallet_htg) - cost
    for v in vouchers:
        v.reseller_paid = True
    commission = commission_amount(r, plan.id, plan.price_htg) * len(vouchers)
    _tx(db, r, "purchase", "wallet", -cost, user=user, commission=commission, batch_id=batch_id,
        voucher_id=vouchers[0].id if len(vouchers) == 1 else None, note=f"{len(vouchers)} × {plan.name}")
    return cost


def on_sale(db: Session, v: Voucher, plan_id: int | None) -> Decimal:
    """Appelé à l'enregistrement d'une vente d'un code revendeur. Retourne la commission."""
    if not db.get(Reseller, v.reseller_id):
        return Decimal("0")
    r = _locked(db, v.reseller_id)
    commission = commission_amount(r, plan_id, v.price_htg)
    if v.reseller_paid:  # prépayé : déjà débité, la vente ne crée pas de dette
        _tx(db, r, "sale", "wallet", Decimal("0"), commission=commission, voucher_id=v.id, note=v.code)
    else:
        due = Decimal(v.price_htg) - commission
        r.balance_htg = Decimal(r.balance_htg) + due
        _tx(db, r, "sale", "balance", due, commission=commission, voucher_id=v.id, note=v.code)
    return commission


def topup(db: Session, reseller_id: int, amount: Decimal, user: User, note: str = "") -> Reseller:
    r = _locked(db, reseller_id)
    r.wallet_htg = Decimal(r.wallet_htg) + amount
    _tx(db, r, "topup", "wallet", amount, user=user, note=note)
    return r


def settle(db: Session, reseller_id: int, amount: Decimal, user: User, note: str = "") -> Reseller:
    r = _locked(db, reseller_id)
    r.balance_htg = Decimal(r.balance_htg) - amount
    _tx(db, r, "settlement", "balance", -amount, user=user, note=note)
    return r


def adjust(db: Session, reseller_id: int, account: str, amount: Decimal, user: User, note: str) -> Reseller:
    r = _locked(db, reseller_id)
    if account == "wallet":
        r.wallet_htg = Decimal(r.wallet_htg) + amount
    else:
        r.balance_htg = Decimal(r.balance_htg) + amount
    _tx(db, r, "adjustment", account, amount, user=user, note=note)
    return r


def refund_unused(db: Session, v: Voucher, user: User | None) -> Decimal:
    """Code prépayé jamais utilisé puis supprimé : on recrédite le portefeuille."""
    if not v.reseller_id or not v.reseller_paid or v.first_login_at:
        return Decimal("0")
    r = _locked(db, v.reseller_id)
    plan = db.get(Plan, v.plan_id)
    amount = Decimal(v.price_htg) - commission_amount(r, plan.id if plan else None, v.price_htg)
    r.wallet_htg = Decimal(r.wallet_htg) + amount
    v.reseller_paid = False
    _tx(db, r, "refund", "wallet", amount, user=user, voucher_id=v.id, note=f"{v.code} non utilisé")
    return amount


def charge_renewal(db: Session, reseller: Reseller, plan: Plan, v: Voucher, renewal, user: User | None) -> Decimal:
    """Renouvellement vendu par un revendeur : prépayé = débit du portefeuille, postpayé = solde dû."""
    r = _locked(db, reseller.id)
    commission = commission_amount(r, plan.id, renewal.amount_htg)
    due = Decimal(renewal.amount_htg) - commission
    if r.billing_mode == "prepaid":
        if due > Decimal(r.wallet_htg) + Decimal(r.credit_limit_htg):
            raise ValueError(f"Solde du portefeuille insuffisant : {due:.2f} HTG requis")
        r.wallet_htg = Decimal(r.wallet_htg) - due
        _tx(db, r, "renewal", "wallet", -due, user=user, commission=commission, voucher_id=v.id, note=f"{v.code} · {plan.name}")
    else:
        r.balance_htg = Decimal(r.balance_htg) + due
        _tx(db, r, "renewal", "balance", due, user=user, commission=commission, voucher_id=v.id, note=f"{v.code} · {plan.name}")
    return commission
