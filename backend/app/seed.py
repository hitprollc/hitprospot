"""Initialisation : compte administrateur et données de démonstration."""
from __future__ import annotations

import os
import random
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .mikrotik.demo import DemoDriver
from .models import Plan, Reseller, Role, Router, RouterDriver, Sale, Site, User, Voucher, VoucherBatch, VoucherStatus, utcnow
from .security import hash_password
from .services.vouchers import generate_batch, sync_plan_to_router

DEMO_PLANS = [
    dict(code="1h", name="1 heure", validity_seconds=3600, rate_down="2M", rate_up="1M", price_htg=Decimal("25"), price_usd=Decimal("0.20"), color="#22c55e", sort_order=1),
    dict(code="1j", name="1 jour", validity_seconds=86400, rate_down="3M", rate_up="1M", price_htg=Decimal("75"), price_usd=Decimal("0.60"), color="#6366f1", sort_order=2),
    dict(code="3j", name="3 jours", validity_seconds=3 * 86400, rate_down="4M", rate_up="2M", price_htg=Decimal("200"), price_usd=Decimal("1.50"), color="#f59e0b", sort_order=3),
    dict(code="7j", name="1 semaine", validity_seconds=7 * 86400, rate_down="5M", rate_up="2M", shared_users=2, price_htg=Decimal("400"), price_usd=Decimal("3.00"), color="#ec4899", sort_order=4),
    dict(code="30j", name="1 mois", validity_seconds=30 * 86400, rate_down="8M", rate_up="3M", shared_users=3, price_htg=Decimal("1250"), price_usd=Decimal("9.50"), color="#0ea5e9", sort_order=5),
    dict(code="5go", name="5 Go", validity_seconds=7 * 86400, data_limit_bytes=5 * 1024**3, rate_down="10M", rate_up="3M", price_htg=Decimal("300"), price_usd=Decimal("2.30"), color="#14b8a6", sort_order=6),
]


def ensure_admin(db: Session) -> User | None:
    if db.execute(select(func.count()).select_from(User)).scalar():
        return None
    email = os.environ.get("HPS_ADMIN_EMAIL", "admin@hitprospot.local")
    password = os.environ.get("HPS_ADMIN_PASSWORD")
    if not password:
        return None
    u = User(email=email, full_name="Administrateur", password_hash=hash_password(password), role=Role.admin)
    db.add(u)
    db.commit()
    return u


def seed_demo(db: Session) -> None:
    """Crée un site, un routeur simulé, des forfaits, un revendeur et quelques lots de codes."""
    if db.execute(select(Router).where(Router.driver == RouterDriver.demo)).first():
        return
    site = db.execute(select(Site).where(Site.name == "Démo - Pétion-Ville")).scalar_one_or_none()
    if not site:
        site = Site(name="Démo - Pétion-Ville", location="Pétion-Ville, Haïti", notes="Site de démonstration")
        db.add(site)
    plans = []
    for d in DEMO_PLANS:
        p = db.execute(select(Plan).where(Plan.code == d["code"])).scalar_one_or_none()
        if not p:
            p = Plan(**d)
            db.add(p)
        plans.append(p)
    reseller = Reseller(name="Boutique Jean (démo)", phone="+509 3700 0000", zone="Pétion-Ville", commission_percent=Decimal("15"))
    db.add(reseller)
    router = Router(name="hAP ax² Démo", driver=RouterDriver.demo, site=site, hotspot_dns_name="wifi.hitprospot.local")
    db.add(router)
    db.commit()
    for p in plans:
        sync_plan_to_router(db, p, router)
    admin = db.execute(select(User).where(User.role == Role.admin)).scalars().first()
    generate_batch(db, plan=plans[0], router=router, quantity=30, created_by=admin, note="Démo 1h")
    generate_batch(db, plan=plans[1], router=router, quantity=40, created_by=admin, note="Démo 1 jour")
    generate_batch(db, plan=plans[1], router=router, quantity=20, created_by=admin, reseller=reseller, note="Stock revendeur")
    generate_batch(db, plan=plans[3], router=router, quantity=10, created_by=admin, note="Démo semaine")
    DemoDriver(db, router.id, router.name).warm(14)
    _demo_history(db, router, plans, reseller)


def _demo_history(db: Session, router: Router, plans: list[Plan], reseller: Reseller) -> None:
    """30 jours de ventes passées (codes expirés) pour alimenter les graphiques."""
    rnd = random.Random(42)
    batch = VoucherBatch(plan_id=plans[1].id, router_id=router.id, quantity=0, note="Historique démo")
    db.add(batch)
    db.flush()
    now = utcnow()
    weights = [30, 40, 10, 8, 3, 9]
    n = 0
    for day in range(30, 0, -1):
        for _ in range(rnd.randint(12, 32)):
            p = rnd.choices(plans, weights=weights)[0]
            at = now - timedelta(days=day, hours=rnd.randint(0, 14), minutes=rnd.randint(0, 59))
            res = reseller if rnd.random() < 0.3 else None
            n += 1
            v = Voucher(code=f"H{n:05d}", password=f"H{n:05d}", plan_id=p.id, router_id=router.id, batch_id=batch.id,
                        reseller_id=res.id if res else None, status=VoucherStatus.expired, price_htg=p.price_htg,
                        price_usd=p.price_usd, pushed=True, first_login_at=at,
                        expires_at=at + timedelta(seconds=p.validity_seconds), created_at=at - timedelta(days=1),
                        bytes_out=rnd.randint(50, 900) * 1024 * 1024, bytes_in=rnd.randint(5, 90) * 1024 * 1024,
                        uptime_seconds=rnd.randint(600, max(601, min(p.validity_seconds, 86400))))
            db.add(v)
            db.flush()
            commission = (p.price_htg * reseller.commission_percent / 100).quantize(Decimal("0.01")) if res else Decimal("0")
            db.add(Sale(voucher_id=v.id, plan_id=p.id, router_id=router.id, reseller_id=v.reseller_id,
                        channel="reseller" if res else "cash", amount_htg=p.price_htg, amount_usd=p.price_usd,
                        commission_htg=commission, created_at=at))
    batch.quantity = batch.pushed_count = n
    db.commit()
