"""Modèle de données HitProSpot.

Principes :
- Le VPS est la source de vérité pour le catalogue (forfaits, vouchers, ventes).
- Le MikroTik est la source de vérité pour l'état réseau (sessions, expiration effective).
- Le worker réconcilie les deux toutes les HPS_SYNC_INTERVAL_SECONDS.
"""
from __future__ import annotations

import enum
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Role(str, enum.Enum):
    admin = "admin"
    operator = "operator"
    reseller = "reseller"


class RouterDriver(str, enum.Enum):
    routeros = "routeros"  # vrai MikroTik RouterOS v7 (API REST)
    demo = "demo"  # routeur simulé (mode démonstration)


class VoucherStatus(str, enum.Enum):
    new = "new"  # créé, pas encore utilisé
    active = "active"  # première connexion faite, horloge d'expiration lancée
    expired = "expired"  # durée / quota / temps épuisé
    disabled = "disabled"  # désactivé manuellement
    deleted = "deleted"  # supprimé du routeur


class PaymentStatus(str, enum.Enum):
    pending = "pending"
    paid = "paid"
    failed = "failed"
    cancelled = "cancelled"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(Enum(Role, name="role"), default=Role.operator)
    language: Mapped[str] = mapped_column(String(5), default="fr")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    reseller_id: Mapped[int | None] = mapped_column(ForeignKey("resellers.id", ondelete="SET NULL"))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Protection contre la force brute : verrouillage temporaire après échecs répétés
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Incrémenté à chaque changement de mot de passe / rôle : invalide les anciens jetons
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Double authentification TOTP (secret chiffré ; codes de secours hachés, usage unique)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    totp_secret: Mapped[str] = mapped_column(String(255), default="", server_default="")
    totp_recovery: Mapped[str] = mapped_column(Text, default="", server_default="")
    totp_last_step: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    reseller: Mapped[Reseller | None] = relationship(foreign_keys=[reseller_id])


class Site(TimestampMixin, Base):
    """Point de distribution Internet (un lieu physique, un ou plusieurs routeurs)."""

    __tablename__ = "sites"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    location: Mapped[str] = mapped_column(String(255), default="")
    notes: Mapped[str] = mapped_column(Text, default="")

    routers: Mapped[list[Router]] = relationship(back_populates="site")


class Router(TimestampMixin, Base):
    __tablename__ = "routers"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(120), unique=True)
    driver: Mapped[RouterDriver] = mapped_column(Enum(RouterDriver, name="router_driver"), default=RouterDriver.routeros)
    # Connexion API (via le tunnel WireGuard : host = IP WireGuard du routeur)
    host: Mapped[str] = mapped_column(String(255), default="")
    port: Mapped[int] = mapped_column(Integer, default=443)
    use_tls: Mapped[bool] = mapped_column(Boolean, default=True)
    # Certificat TLS du routeur épinglé (empreinte SHA-256 + PEM) : vérifié à chaque connexion
    tls_fingerprint: Mapped[str] = mapped_column(String(64), default="", server_default="")
    tls_cert_pem: Mapped[str] = mapped_column(Text, default="", server_default="")
    api_username: Mapped[str] = mapped_column(String(64), default="hitprospot")
    api_password_enc: Mapped[str] = mapped_column(Text, default="")
    # WireGuard
    # Accès à l'API du routeur : "wireguard" (tunnel vers le VPS) ou "lan" (mini-PC sur le même réseau)
    access: Mapped[str] = mapped_column(String(10), default="wireguard", server_default="wireguard")
    wg_ip: Mapped[str | None] = mapped_column(String(45), unique=True)
    wg_public_key: Mapped[str] = mapped_column(String(64), default="")
    wg_private_key_enc: Mapped[str] = mapped_column(Text, default="")
    # Hotspot
    hotspot_server: Mapped[str] = mapped_column(String(64), default="hps-hotspot")
    hotspot_dns_name: Mapped[str] = mapped_column(String(255), default="wifi.hitprospot.local")
    timezone: Mapped[str] = mapped_column(String(64), default="America/Port-au-Prince")
    # État (rempli par le worker)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    online: Mapped[bool] = mapped_column(Boolean, default=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str] = mapped_column(Text, default="")
    stats: Mapped[dict] = mapped_column(JSON, default=dict)  # identity, version, cpu, uptime, active_count...
    portal: Mapped[dict] = mapped_column(JSON, default=dict)  # surcharge du thème du portail captif

    site: Mapped[Site | None] = relationship(back_populates="routers")


class Plan(TimestampMixin, Base):
    """Forfait : durée, quota, vitesse, appareils, prix."""

    __tablename__ = "plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)  # sert à nommer le profil MikroTik "hps-<code>"
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    # Durée de validité calendaire comptée depuis la 1re connexion (0 = illimitée)
    validity_seconds: Mapped[int] = mapped_column(Integer, default=86400)
    # Temps de connexion cumulé maximum (0 = illimité)
    uptime_limit_seconds: Mapped[int] = mapped_column(Integer, default=0)
    # Quota de données total (0 = illimité)
    data_limit_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    # Vitesse, format MikroTik ("512k", "2M", "10M")
    rate_down: Mapped[str] = mapped_column(String(16), default="2M")
    rate_up: Mapped[str] = mapped_column(String(16), default="1M")
    shared_users: Mapped[int] = mapped_column(Integer, default=1)  # appareils simultanés par code
    # Anti-partage : le code est lié à l'adresse MAC du 1er appareil (appliqué par le MikroTik)
    lock_mac: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Bande passante avancée (module 7), traduite dans le rate-limit du profil MikroTik
    priority: Mapped[int] = mapped_column(Integer, default=8, server_default="8")  # 1 = la plus haute
    burst_down: Mapped[str] = mapped_column(String(16), default="", server_default="")  # "" = pas de rafale
    burst_up: Mapped[str] = mapped_column(String(16), default="", server_default="")
    burst_time: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # secondes
    min_down: Mapped[str] = mapped_column(String(16), default="", server_default="")  # débit garanti (limit-at)
    min_up: Mapped[str] = mapped_column(String(16), default="", server_default="")
    # Usage raisonnable : au-delà de fup_bytes consommés, le code passe au débit réduit
    fup_bytes: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    fup_rate_down: Mapped[str] = mapped_column(String(16), default="", server_default="")
    fup_rate_up: Mapped[str] = mapped_column(String(16), default="", server_default="")
    price_htg: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    price_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_public: Mapped[bool] = mapped_column(Boolean, default=True)  # visible sur le portail / achat en ligne
    color: Mapped[str] = mapped_column(String(16), default="#6366f1")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    @property
    def profile_name(self) -> str:
        return f"hps-{self.code}"

    @property
    def fup_profile_name(self) -> str:
        return f"hps-{self.code}-fup"


class Reseller(TimestampMixin, Base):
    __tablename__ = "resellers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(40), default="")
    zone: Mapped[str] = mapped_column(String(120), default="")
    commission_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=10)
    balance_htg: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)  # montant dû par le revendeur
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    # postpaid : le revendeur reverse les ventes après coup (solde dû)
    # prepaid  : son portefeuille est débité à la création des codes (prix - commission)
    billing_mode: Mapped[str] = mapped_column(String(10), default="postpaid", server_default="postpaid")
    wallet_htg: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    credit_limit_htg: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    plan_commissions: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")  # {"<plan_id>": pourcentage}
    permissions: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")  # voir services/resellers.py


class ResellerTransaction(Base):
    """Mouvement du portefeuille (prépayé) ou du solde dû (postpayé) d'un revendeur."""

    __tablename__ = "reseller_transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    reseller_id: Mapped[int] = mapped_column(ForeignKey("resellers.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # topup | purchase | sale | settlement | adjustment | refund | renewal
    account: Mapped[str] = mapped_column(String(10), default="wallet")  # wallet | balance
    amount_htg: Mapped[Decimal] = mapped_column(Numeric(12, 2))  # effet signé sur le compte
    commission_htg: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    wallet_after: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    voucher_id: Mapped[int | None] = mapped_column(ForeignKey("vouchers.id", ondelete="SET NULL"))
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("voucher_batches.id", ondelete="SET NULL"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    note: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class VoucherBatch(Base):
    __tablename__ = "voucher_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id"))
    router_id: Mapped[int] = mapped_column(ForeignKey("routers.id", ondelete="CASCADE"))
    reseller_id: Mapped[int | None] = mapped_column(ForeignKey("resellers.id", ondelete="SET NULL"))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    quantity: Mapped[int] = mapped_column(Integer)
    prefix: Mapped[str] = mapped_column(String(10), default="")
    code_length: Mapped[int] = mapped_column(Integer, default=6)
    charset: Mapped[str] = mapped_column(String(16), default="digits")  # digits | upper | alnum
    same_password: Mapped[bool] = mapped_column(Boolean, default=True)  # code = identifiant = mot de passe
    note: Mapped[str] = mapped_column(String(255), default="")
    pushed_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    plan: Mapped[Plan] = relationship()
    router: Mapped[Router] = relationship()
    reseller: Mapped[Reseller | None] = relationship()


class Voucher(Base):
    __tablename__ = "vouchers"
    __table_args__ = (
        UniqueConstraint("router_id", "code", name="uq_voucher_router_code"),
        Index("ix_voucher_status_router", "status", "router_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32))
    password: Mapped[str] = mapped_column(String(32))
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id"))
    router_id: Mapped[int] = mapped_column(ForeignKey("routers.id", ondelete="CASCADE"))
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("voucher_batches.id", ondelete="SET NULL"), index=True)
    reseller_id: Mapped[int | None] = mapped_column(ForeignKey("resellers.id", ondelete="SET NULL"), index=True)
    status: Mapped[VoucherStatus] = mapped_column(Enum(VoucherStatus, name="voucher_status"), default=VoucherStatus.new)
    price_htg: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    price_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    pushed: Mapped[bool] = mapped_column(Boolean, default=False)  # présent sur le MikroTik
    push_error: Mapped[str] = mapped_column(Text, default="")
    first_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_mac: Mapped[str] = mapped_column(String(32), default="")
    bound_mac: Mapped[str] = mapped_column(String(32), default="", server_default="")  # MAC verrouillée
    # revendeur prépayé : déjà débité à la création (la vente n'augmente pas son solde dû)
    reseller_paid: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    fup_applied: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # débit réduit (FUP)
    bytes_in: Mapped[int] = mapped_column(BigInteger, default=0)
    bytes_out: Mapped[int] = mapped_column(BigInteger, default=0)
    uptime_seconds: Mapped[int] = mapped_column(Integer, default=0)
    # Code transféré d'un autre site : consommation déjà faite ailleurs (les compteurs du routeur
    # actuel repartent de zéro) et ancien routeur à nettoyer s'il était injoignable au transfert.
    carried_bytes: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    carried_uptime: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    stale_router_id: Mapped[int | None] = mapped_column(ForeignKey("routers.id", ondelete="SET NULL"), index=True)
    roamed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    plan: Mapped[Plan] = relationship()
    router: Mapped[Router] = relationship(foreign_keys=[router_id])
    reseller: Mapped[Reseller | None] = relationship()

    @property
    def used_bytes(self) -> int:
        return int(self.bytes_in or 0) + int(self.bytes_out or 0) + int(self.carried_bytes or 0)

    @property
    def used_uptime(self) -> int:
        return int(self.uptime_seconds or 0) + int(self.carried_uptime or 0)


class Sale(Base):
    """Une vente = un voucher activé (1re connexion) ou payé en ligne."""

    __tablename__ = "sales"
    __table_args__ = (
        # une seule vente « initiale » par code ; chaque renouvellement crée sa propre vente
        Index("uq_sales_voucher_initial", "voucher_id", unique=True,
              postgresql_where=text("renewal_id IS NULL"), sqlite_where=text("renewal_id IS NULL")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    voucher_id: Mapped[int | None] = mapped_column(ForeignKey("vouchers.id", ondelete="SET NULL"), index=True)
    renewal_id: Mapped[int | None] = mapped_column(ForeignKey("renewals.id", ondelete="SET NULL"), unique=True)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"))
    router_id: Mapped[int | None] = mapped_column(ForeignKey("routers.id", ondelete="SET NULL"), index=True)
    reseller_id: Mapped[int | None] = mapped_column(ForeignKey("resellers.id", ondelete="SET NULL"), index=True)
    channel: Mapped[str] = mapped_column(String(20), default="cash")  # cash | reseller | moncash | natcash | demo
    amount_htg: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    commission_htg: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    plan: Mapped[Plan | None] = relationship()
    voucher: Mapped[Voucher | None] = relationship()
    reseller: Mapped[Reseller | None] = relationship()
    router: Mapped[Router | None] = relationship()


class Payment(TimestampMixin, Base):
    __tablename__ = "payments"
    __table_args__ = (
        # une transaction fournisseur ne peut servir qu'à une seule commande (anti-rejeu)
        Index("uq_payment_provider_ref", "provider", "provider_reference", unique=True,
              postgresql_where=text("provider_reference <> ''"), sqlite_where=text("provider_reference <> ''")),
        UniqueConstraint("voucher_id", name="uq_payments_voucher_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(20))  # moncash | natcash | demo
    order_id: Mapped[str] = mapped_column(String(64), unique=True)
    status: Mapped[PaymentStatus] = mapped_column(Enum(PaymentStatus, name="payment_status"), default=PaymentStatus.pending)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="HTG")
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id"))
    router_id: Mapped[int] = mapped_column(ForeignKey("routers.id", ondelete="CASCADE"))
    # un paiement confirmé donne droit à UN SEUL code (contrainte d'unicité en base)
    voucher_id: Mapped[int | None] = mapped_column(ForeignKey("vouchers.id", ondelete="SET NULL"))
    # paiement d'un renouvellement : le code existant est prolongé au lieu d'en créer un nouveau
    renew_voucher_id: Mapped[int | None] = mapped_column(ForeignKey("vouchers.id", ondelete="SET NULL"))
    # jeton secret donnant accès à la page de résultat (affichage du code)
    access_token: Mapped[str] = mapped_column(String(64), default="", server_default="")
    payer_phone: Mapped[str] = mapped_column(String(40), default="")
    # code promo appliqué : amount = prix du forfait - discount
    promo_id: Mapped[int | None] = mapped_column(ForeignKey("promo_codes.id", ondelete="SET NULL"))
    discount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    provider_reference: Mapped[str] = mapped_column(String(128), default="")
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    plan: Mapped[Plan] = relationship()
    router: Mapped[Router] = relationship()
    voucher: Mapped[Voucher | None] = relationship(foreign_keys=[voucher_id])


class PushSubscription(Base):
    """Abonnement Web Push d'un téléphone (application client) : alerte avant l'expiration d'un code."""

    __tablename__ = "push_subscriptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    endpoint: Mapped[str] = mapped_column(String(1024), unique=True)  # URL du service push du navigateur
    p256dh: Mapped[str] = mapped_column(String(255))
    auth: Mapped[str] = mapped_column(String(64))
    lang: Mapped[str] = mapped_column(String(5), default="fr")
    failures: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PushTarget(Base):
    """Code suivi par un abonnement (le même téléphone peut suivre plusieurs codes)."""

    __tablename__ = "push_targets"
    __table_args__ = (UniqueConstraint("subscription_id", "voucher_id", name="uq_push_target"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    subscription_id: Mapped[int] = mapped_column(ForeignKey("push_subscriptions.id", ondelete="CASCADE"), index=True)
    voucher_id: Mapped[int] = mapped_column(ForeignKey("vouchers.id", ondelete="CASCADE"), index=True)
    # échéance pour laquelle l'alerte a été envoyée (un renouvellement repousse l'échéance : nouvelle alerte)
    notified_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Expense(TimestampMixin, Base):
    """Dépense d'exploitation (abonnement Starlink, électricité, matériel…) pour le calcul du bénéfice."""

    __tablename__ = "expenses"
    id: Mapped[int] = mapped_column(primary_key=True)
    spent_on: Mapped[date] = mapped_column(Date, index=True)  # date locale (Haïti)
    category: Mapped[str] = mapped_column(String(40), default="autre")
    description: Mapped[str] = mapped_column(String(255), default="")
    amount_htg: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    router_id: Mapped[int | None] = mapped_column(ForeignKey("routers.id", ondelete="SET NULL"), index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class PromoCode(TimestampMixin, Base):
    """Code promo saisi par le client lors de l'achat en ligne (rabais en % ou montant fixe)."""

    __tablename__ = "promo_codes"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, index=True)  # stocké en majuscules
    percent: Mapped[int] = mapped_column(Integer, default=0)  # 1-100 ; 0 = montant fixe
    amount_htg: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    plan_ids: Mapped[list] = mapped_column(JSON, default=list)  # vide = tous les forfaits
    renewals: Mapped[bool] = mapped_column(Boolean, default=True)  # valable aussi pour un renouvellement
    max_uses: Mapped[int] = mapped_column(Integer, default=0)  # 0 = illimité
    uses: Mapped[int] = mapped_column(Integer, default=0)  # paiements confirmés
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str] = mapped_column(String(255), default="")


class Renewal(Base):
    """Renouvellement d'un code existant (le client garde son code).

    Enregistré d'abord en base (avec la vente), puis appliqué sur le MikroTik. Si le routeur est
    injoignable, le renouvellement reste « pending » et le worker le réapplique à chaque cycle.
    """

    __tablename__ = "renewals"
    id: Mapped[int] = mapped_column(primary_key=True)
    voucher_id: Mapped[int] = mapped_column(ForeignKey("vouchers.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id"))
    previous_plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"))
    previous_status: Mapped[str] = mapped_column(String(20), default="")
    previous_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    new_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    validity_seconds: Mapped[int] = mapped_column(Integer, default=0)
    amount_htg: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    channel: Mapped[str] = mapped_column(String(20), default="manual")  # manual | reseller | <fournisseur de paiement>
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"), unique=True)
    reseller_id: Mapped[int | None] = mapped_column(ForeignKey("resellers.id", ondelete="SET NULL"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)  # pending | applied | failed
    mode: Mapped[str] = mapped_column(String(12), default="")  # extended | reset | added | repushed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    voucher: Mapped[Voucher] = relationship()
    plan: Mapped[Plan] = relationship(foreign_keys=[plan_id])


class Notification(Base):
    """Journal des notifications envoyées (WhatsApp) : alertes routeur, saturation, rapports."""

    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(String(20), default="whatsapp")
    kind: Mapped[str] = mapped_column(String(30), index=True)  # router_down | router_up | saturation | daily_report | test
    router_id: Mapped[int | None] = mapped_column(ForeignKey("routers.id", ondelete="CASCADE"), index=True)
    recipient: Mapped[str] = mapped_column(String(40), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(10), default="sent")  # sent | failed | skipped
    provider_id: Mapped[str] = mapped_column(String(128), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    dedup_key: Mapped[str] = mapped_column(String(80), default="", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class WanLink(Base):
    """Connexion Internet d'un routeur (Starlink ou autre) : supervision et répartition multi-WAN."""

    __tablename__ = "wan_links"
    __table_args__ = (UniqueConstraint("router_id", "interface", name="uq_wan_router_interface"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    router_id: Mapped[int] = mapped_column(ForeignKey("routers.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    interface: Mapped[str] = mapped_column(String(60))
    gateway: Mapped[str] = mapped_column(String(64), default="")
    kind: Mapped[str] = mapped_column(String(20), default="starlink")  # starlink | fibre | 4g | autre
    role: Mapped[str] = mapped_column(String(10), default="primary")  # primary | backup | balance
    priority: Mapped[int] = mapped_column(Integer, default=1)  # ordre de secours (1 = principal)
    weight: Mapped[int] = mapped_column(Integer, default=1)  # part de la répartition de charge
    capacity_down_mbps: Mapped[int] = mapped_column(Integer, default=0)
    capacity_up_mbps: Mapped[int] = mapped_column(Integer, default=0)
    ping_target: Mapped[str] = mapped_column(String(64), default="1.1.1.1")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # état courant (dernière mesure)
    online: Mapped[bool | None] = mapped_column(Boolean)
    rx_bps: Mapped[int] = mapped_column(BigInteger, default=0)
    tx_bps: Mapped[int] = mapped_column(BigInteger, default=0)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    loss_pct: Mapped[float | None] = mapped_column(Float)
    last_rx_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    last_tx_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    last_sample_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WanSample(Base):
    """Mesure périodique d'un lien (débit moyen depuis la mesure précédente, latence, perte)."""

    __tablename__ = "wan_samples"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    link_id: Mapped[int] = mapped_column(ForeignKey("wan_links.id", ondelete="CASCADE"))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    rx_bps: Mapped[int] = mapped_column(BigInteger, default=0)
    tx_bps: Mapped[int] = mapped_column(BigInteger, default=0)
    rx_bytes: Mapped[int] = mapped_column(BigInteger, default=0)  # consommés depuis la mesure précédente
    tx_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    loss_pct: Mapped[float | None] = mapped_column(Float)
    up: Mapped[bool] = mapped_column(Boolean, default=True)

    __table_args__ = (Index("ix_wan_samples_link_ts", "link_id", "ts"),)


class WanOutage(Base):
    __tablename__ = "wan_outages"
    id: Mapped[int] = mapped_column(primary_key=True)
    link_id: Mapped[int] = mapped_column(ForeignKey("wan_links.id", ondelete="CASCADE"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(String(120), default="")


class SpeedTest(Base):
    __tablename__ = "speed_tests"
    id: Mapped[int] = mapped_column(primary_key=True)
    link_id: Mapped[int | None] = mapped_column(ForeignKey("wan_links.id", ondelete="CASCADE"), index=True)
    router_id: Mapped[int] = mapped_column(ForeignKey("routers.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    down_mbps: Mapped[float | None] = mapped_column(Float)
    bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    seconds: Mapped[float] = mapped_column(Float, default=0)
    status: Mapped[str] = mapped_column(String(10), default="ok")  # ok | failed | skipped
    error: Mapped[str] = mapped_column(Text, default="")


class PaymentEvent(Base):
    """Journal des événements d'un paiement (création, retours, vérifications, erreurs, réconciliation)."""

    __tablename__ = "payment_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id", ondelete="CASCADE"), index=True)
    event: Mapped[str] = mapped_column(String(40))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class SecurityEvent(Base):
    """Tentatives d'utilisation non autorisées remontées par les routeurs (journal hotspot, TTL...)."""

    __tablename__ = "security_events"
    __table_args__ = (UniqueConstraint("router_id", "dedup_key", name="uq_security_event_dedup"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    router_id: Mapped[int | None] = mapped_column(ForeignKey("routers.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # login_failed | mac_mismatch | tethering | ...
    code: Mapped[str] = mapped_column(String(32), default="")
    mac: Mapped[str] = mapped_column(String(32), default="")
    ip: Mapped[str] = mapped_column(String(45), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    dedup_key: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str] = mapped_column(String(64), default="")
    entity_id: Mapped[str] = mapped_column(String(64), default="")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class DemoState(Base):
    """État du routeur simulé (partagé entre l'API et le worker)."""

    __tablename__ = "demo_state"
    router_id: Mapped[int] = mapped_column(ForeignKey("routers.id", ondelete="CASCADE"), primary_key=True)
    state: Mapped[dict] = mapped_column(JSON, default=dict)


class BackupRun(Base):
    """Sauvegarde chiffrée (base PostgreSQL + configurations MikroTik), locale et/ou S3."""

    __tablename__ = "backup_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    kind: Mapped[str] = mapped_column(String(10), default="auto")  # auto | manual
    status: Mapped[str] = mapped_column(String(10), default="running")  # running | ok | partial | failed
    filename: Mapped[str] = mapped_column(String(120), default="")
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="")
    local_path: Mapped[str] = mapped_column(String(255), default="")  # "" = supprimé (rétention)
    s3_key: Mapped[str] = mapped_column(String(255), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    details: Mapped[dict] = mapped_column(JSON, default=dict)  # routeurs exportés, révision, tailles
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
