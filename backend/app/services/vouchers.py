"""Génération des vouchers et synchronisation des forfaits vers les MikroTik."""
from __future__ import annotations

import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..mikrotik.base import HotspotUserSpec, ProfileSpec, RouterError, format_ros_duration
from ..mikrotik.factory import get_driver
from ..mikrotik.scripts import GUARD_SCHEDULER, ROUTER_SCRIPTS, SCRIPT_POLICY, on_login_script
from .bandwidth import parent_for, rate_limit
from ..models import Plan, Reseller, Router, User, Voucher, VoucherBatch

CHARSETS = {
    "digits": "0123456789",
    "upper": "ABCDEFGHJKMNPQRSTUVWXYZ",  # sans I, L, O (confusion)
    "alnum": "ABCDEFGHJKMNPQRSTUVWXYZ23456789",  # sans 0/O, 1/I/L
    "lower": "abcdefghjkmnpqrstuvwxyz23456789",
}
MAX_BATCH = 2000


def profile_spec(plan: Plan, parent_queue: str = "", fup: bool = False) -> ProfileSpec:
    cookie = format_ros_duration(min(plan.validity_seconds, 86400 * 30)) if plan.validity_seconds else "1d"
    return ProfileSpec(
        name=plan.fup_profile_name if fup else plan.profile_name,
        rate_limit=rate_limit(plan, fup),
        parent_queue=parent_queue,
        shared_users=max(1, plan.shared_users),
        validity_seconds=plan.validity_seconds,
        on_login=on_login_script(plan.validity_seconds, plan.lock_mac),
        mac_cookie_timeout=cookie,
        lock_mac=plan.lock_mac,
    )


def ensure_profiles(db: Session, drv, router: Router | None, plan: Plan, detach: bool = False) -> None:
    """Profil du forfait (+ profil réduit d'usage raisonnable), rattaché à la file parente si active."""
    parent = "none" if detach else parent_for(db, router)
    drv.ensure_profile(profile_spec(plan, parent))
    if plan.fup_bytes:
        drv.ensure_profile(profile_spec(plan, parent, fup=True))


def ensure_router_scripts(drv) -> None:
    """Installe / met à jour les scripts d'expiration autonome (hps-start, hps-expire, hps-guard)."""
    for name, source in ROUTER_SCRIPTS.items():
        drv.ensure_script(name, source, SCRIPT_POLICY)
    g = GUARD_SCHEDULER
    drv.ensure_scheduler(g["name"], g["interval"], g["on-event"], g["policy"], g["start-time"], g["comment"])


def sync_plan_to_router(db: Session, plan: Plan, router: Router) -> None:
    drv = get_driver(db, router)
    try:
        ensure_router_scripts(drv)
        ensure_profiles(db, drv, router, plan)
    finally:
        drv.close()


def sync_plan_everywhere(db: Session, plan: Plan) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for r in db.execute(select(Router).where(Router.is_enabled.is_(True))).scalars():
        try:
            sync_plan_to_router(db, plan, r)
            out[r.name] = None
        except RouterError as e:
            out[r.name] = str(e)
    return out


def _random_code(length: int, charset: str, prefix: str) -> str:
    alphabet = CHARSETS.get(charset, CHARSETS["digits"])
    return prefix + "".join(secrets.choice(alphabet) for _ in range(length))


def user_spec(v: Voucher, plan: Plan, router: Router) -> HotspotUserSpec:
    return HotspotUserSpec(
        name=v.code,
        password=v.password,
        profile=plan.profile_name,
        comment=f"hps|v={v.id}|b={v.batch_id or 0}",
        server="all",
        limit_uptime_seconds=plan.uptime_limit_seconds,
        limit_bytes_total=plan.data_limit_bytes,
    )


def push_vouchers(db: Session, router: Router, vouchers: list[Voucher]) -> tuple[int, list[str]]:
    """Envoie les vouchers sur le routeur. Retourne (nb_ok, erreurs)."""
    if not vouchers:
        return 0, []
    plans = {p.id: p for p in db.execute(select(Plan).where(Plan.id.in_({v.plan_id for v in vouchers}))).scalars()}
    drv = get_driver(db, router)
    errors: list[str] = []
    ok = 0
    try:
        ensure_router_scripts(drv)
        for p in plans.values():
            ensure_profiles(db, drv, router, p)
        results = dict(drv.add_users([user_spec(v, plans[v.plan_id], router) for v in vouchers]))
    except RouterError as e:
        for v in vouchers:
            v.push_error = str(e)
        db.commit()
        return 0, [str(e)]
    finally:
        drv.close()
    for v in vouchers:
        err = results.get(v.code)
        if err and "already have" not in err:
            v.pushed = False
            v.push_error = err
            errors.append(f"{v.code}: {err}")
        else:
            v.pushed = True
            v.push_error = ""
            ok += 1
    db.commit()
    return ok, errors


def create_batch_records(
    db: Session,
    *,
    plan: Plan,
    router: Router,
    quantity: int,
    created_by: User | None,
    reseller: Reseller | None = None,
    prefix: str = "",
    code_length: int = 6,
    charset: str = "digits",
    same_password: bool = True,
    note: str = "",
) -> tuple[VoucherBatch, list[Voucher]]:
    """Crée le lot et ses codes dans la transaction courante (flush, sans commit ni envoi au routeur)."""
    if not 1 <= quantity <= MAX_BATCH:
        raise ValueError(f"quantité entre 1 et {MAX_BATCH}")
    if not 4 <= code_length <= 16:
        raise ValueError("longueur du code entre 4 et 16")
    batch = VoucherBatch(
        plan_id=plan.id,
        router_id=router.id,
        reseller_id=reseller.id if reseller else None,
        created_by_id=created_by.id if created_by else None,
        quantity=quantity,
        prefix=prefix,
        code_length=code_length,
        charset=charset,
        same_password=same_password,
        note=note,
    )
    db.add(batch)
    db.flush()

    existing = set(db.execute(select(Voucher.code).where(Voucher.router_id == router.id)).scalars())
    codes: list[str] = []
    attempts = 0
    while len(codes) < quantity:
        attempts += 1
        if attempts > quantity * 50:
            raise ValueError("espace de codes insuffisant : augmentez la longueur")
        c = _random_code(code_length, charset, prefix)
        if c not in existing:
            existing.add(c)
            codes.append(c)

    vouchers = []
    for c in codes:
        pwd = c if same_password else _random_code(max(4, code_length - 2), "digits", "")
        v = Voucher(
            code=c,
            password=pwd,
            plan_id=plan.id,
            router_id=router.id,
            batch_id=batch.id,
            reseller_id=reseller.id if reseller else None,
            price_htg=plan.price_htg,
            price_usd=plan.price_usd,
        )
        db.add(v)
        vouchers.append(v)
    db.flush()
    return batch, vouchers


def generate_batch(
    db: Session,
    *,
    plan: Plan,
    router: Router,
    quantity: int,
    created_by: User | None,
    reseller: Reseller | None = None,
    prefix: str = "",
    code_length: int = 6,
    charset: str = "digits",
    same_password: bool = True,
    note: str = "",
    push: bool = True,
) -> tuple[VoucherBatch, list[Voucher], list[str]]:
    try:
        batch, vouchers = create_batch_records(
            db, plan=plan, router=router, quantity=quantity, created_by=created_by, reseller=reseller,
            prefix=prefix, code_length=code_length, charset=charset, same_password=same_password, note=note,
        )
        if reseller and reseller.billing_mode == "prepaid":
            from .resellers import charge_purchase

            charge_purchase(db, reseller, plan, vouchers, created_by, batch_id=batch.id)
    except Exception:
        db.rollback()
        raise
    db.commit()

    errors: list[str] = []
    if push:
        ok, errors = push_vouchers(db, router, vouchers)
        batch.pushed_count = ok
        db.commit()
    return batch, vouchers, errors
