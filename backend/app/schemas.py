from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from .models import PaymentStatus, Role, RouterDriver, VoucherStatus

RATE_RE = re.compile(r"^\d+(\.\d+)?[kMG]?$")


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Auth / users ---------------------------------------------------------
class LoginIn(BaseModel):
    email: str
    password: str


class TokenOut(BaseModel):
    access_token: str = ""
    token_type: str = "bearer"
    user: UserOut | None = None
    # 2FA active : pas encore de jeton d'accès, il faut confirmer avec /api/auth/login/2fa
    mfa_required: bool = False
    mfa_token: str = ""


class UserOut(ORM):
    id: int
    email: str
    full_name: str
    role: Role
    language: str
    is_active: bool
    reseller_id: int | None
    last_login_at: datetime | None
    totp_enabled: bool = False


class UserIn(BaseModel):
    email: EmailStr
    full_name: str = ""
    password: str | None = Field(default=None, min_length=8)
    role: Role = Role.operator
    language: str = "fr"
    is_active: bool = True
    reseller_id: int | None = None


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)


class ProfileUpdate(BaseModel):
    full_name: str | None = None
    language: str | None = None


# --- Sites / routers --------------------------------------------------------
class SiteIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    location: str = ""
    notes: str = ""


class SiteOut(ORM, SiteIn):
    id: int


class RouterIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    site_id: int | None = None
    driver: RouterDriver = RouterDriver.routeros
    host: str = ""  # vide = IP WireGuard attribuée automatiquement (accès lan : IP locale du MikroTik)
    access: str | None = Field(default=None, pattern=r"^(wireguard|lan)$")  # None = selon le mode de déploiement
    port: int = 443
    use_tls: bool = True
    api_username: str = "hitprospot"
    api_password: str | None = None  # vide = générée automatiquement
    hotspot_server: str = "hps-hotspot"
    hotspot_dns_name: str = "wifi.hitprospot.local"
    timezone: str = "America/Port-au-Prince"
    is_enabled: bool = True
    portal: dict = {}


class RouterOut(ORM):
    id: int
    name: str
    site_id: int | None
    driver: RouterDriver
    host: str
    access: str
    port: int
    use_tls: bool
    api_username: str
    wg_ip: str | None
    wg_public_key: str
    tls_fingerprint: str
    hotspot_server: str
    hotspot_dns_name: str
    timezone: str
    is_enabled: bool
    online: bool
    last_seen_at: datetime | None
    last_error: str
    stats: dict
    portal: dict
    created_at: datetime


class HotspotScriptIn(BaseModel):
    lan_interface: str = "ether2"
    wan_interface: str = "ether1"
    network_cidr: str = "10.10.0.0/22"
    gateway_ip: str = "10.10.0.1"
    pool_range: str = "10.10.0.10-10.10.3.250"


# --- Plans ---------------------------------------------------------------
class PlanIn(BaseModel):
    code: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,38}$")
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    validity_seconds: int = Field(ge=0, default=86400)
    uptime_limit_seconds: int = Field(ge=0, default=0)
    data_limit_bytes: int = Field(ge=0, default=0)
    rate_down: str = "2M"
    rate_up: str = "1M"
    shared_users: int = Field(ge=1, le=50, default=1)
    lock_mac: bool = False  # code lié à l'appareil de la 1re connexion
    priority: int = Field(ge=1, le=8, default=8)
    burst_down: str = ""
    burst_up: str = ""
    burst_time: int = Field(ge=0, le=600, default=0)
    min_down: str = ""
    min_up: str = ""
    fup_bytes: int = Field(ge=0, default=0)
    fup_rate_down: str = ""
    fup_rate_up: str = ""
    price_htg: Decimal = Field(ge=0, default=Decimal("0"))
    price_usd: Decimal = Field(ge=0, default=Decimal("0"))
    is_active: bool = True
    is_public: bool = True
    color: str = "#6366f1"
    sort_order: int = 0

    @field_validator("rate_down", "rate_up")
    @classmethod
    def _rate(cls, v: str) -> str:
        if not RATE_RE.match(v):
            raise ValueError("format MikroTik attendu : 512k, 2M, 10M")
        return v

    @field_validator("burst_down", "burst_up", "min_down", "min_up", "fup_rate_down", "fup_rate_up")
    @classmethod
    def _opt_rate(cls, v: str) -> str:
        v = v.strip()
        if v and not RATE_RE.match(v):
            raise ValueError("format MikroTik attendu : 512k, 2M, 10M")
        return v

    @model_validator(mode="after")
    def _lock(self):
        if self.lock_mac and self.shared_users != 1:
            raise ValueError("le verrouillage sur un appareil exige 1 appareil simultané par code")
        from .services.bandwidth import check_plan

        check_plan(self.model_dump())
        return self


class SecurityScriptIn(BaseModel):
    lan_interface: str = Field(default="ether2", pattern=r"^[A-Za-z0-9._-]{1,32}$")
    isolate: bool = True
    block_management: bool = True
    block_ipv6: bool = True
    disable_fasttrack: bool = True
    ttl_detect: bool = True
    ttl_enforce: bool = False
    conn_limit: int = Field(default=300, ge=0, le=5000)
    portal_ip: str = Field(default="", pattern=r"^[0-9.]*$")  # mode local : IP du mini-PC autorisée aux clients
    mgmt_networks: str = Field(default="", pattern=r"^[0-9./,]*$")


class PlanOut(ORM, PlanIn):
    id: int
    profile_name: str


# --- Resellers --------------------------------------------------------------
class ResellerPermissions(BaseModel):
    generate: bool = True
    sell: bool = True
    renew: bool = False
    view_sessions: bool = False
    max_batch: int = Field(default=100, ge=1, le=2000)
    plan_ids: list[int] = []
    router_ids: list[int] = []


class ResellerIn(BaseModel):
    name: str = Field(min_length=1)
    phone: str = ""
    zone: str = ""
    commission_percent: Decimal = Field(ge=0, le=100, default=Decimal("10"))
    is_active: bool = True
    notes: str = ""
    billing_mode: str = Field(default="postpaid", pattern=r"^(postpaid|prepaid)$")
    credit_limit_htg: Decimal = Field(ge=0, default=Decimal("0"))
    plan_commissions: dict[str, Decimal] = {}
    permissions: ResellerPermissions = ResellerPermissions()

    @model_validator(mode="after")
    def _check_commissions(self):
        for k, v in self.plan_commissions.items():
            if not k.isdigit() or not (0 <= v <= 100):
                raise ValueError("Commission par forfait invalide (0 à 100 %)")
        return self


class ResellerOut(ORM, ResellerIn):
    id: int
    balance_htg: Decimal
    wallet_htg: Decimal

    @field_validator("permissions", mode="before")
    @classmethod
    def _perms(cls, v):
        return v or {}

    @field_validator("plan_commissions", mode="before")
    @classmethod
    def _pc(cls, v):
        return v or {}


class SettleIn(BaseModel):
    amount_htg: Decimal = Field(gt=0)
    note: str = Field(default="", max_length=255)


class AdjustIn(BaseModel):
    account: str = Field(pattern=r"^(wallet|balance)$")
    amount_htg: Decimal  # signé
    note: str = Field(min_length=3, max_length=255)


class ResellerTxOut(ORM):
    id: int
    kind: str
    account: str
    amount_htg: Decimal
    commission_htg: Decimal
    wallet_after: Decimal
    balance_after: Decimal
    voucher_id: int | None
    batch_id: int | None
    note: str
    created_at: datetime


class ResellerBatchIn(BaseModel):
    plan_id: int
    router_id: int
    quantity: int = Field(ge=1, le=2000)
    note: str = Field(default="", max_length=255)


class RenewalOut(ORM):
    id: int
    voucher_id: int
    code: str = ""
    plan_id: int
    plan_name: str = ""
    previous_plan_id: int | None
    previous_status: str
    previous_expires_at: datetime | None
    new_expires_at: datetime | None
    amount_htg: Decimal
    amount_usd: Decimal
    channel: str
    payment_id: int | None
    reseller_id: int | None
    status: str
    mode: str
    attempts: int
    error: str
    note: str
    created_at: datetime
    applied_at: datetime | None


class ResellerRenewIn(BaseModel):
    code: str = Field(min_length=3, max_length=64)
    plan_id: int
    router_id: int | None = None


class ResellerSellIn(BaseModel):
    plan_id: int
    router_id: int


# --- Vouchers -------------------------------------------------------------
class BatchIn(BaseModel):
    plan_id: int
    router_id: int
    quantity: int = Field(ge=1, le=2000)
    reseller_id: int | None = None
    prefix: str = Field(default="", pattern=r"^[A-Za-z0-9]{0,6}$")
    code_length: int = Field(ge=4, le=16, default=6)
    charset: str = Field(default="digits", pattern=r"^(digits|upper|alnum|lower)$")
    same_password: bool = True
    note: str = ""


class VoucherOut(ORM):
    id: int
    code: str
    password: str
    plan_id: int
    router_id: int
    batch_id: int | None
    reseller_id: int | None
    status: VoucherStatus
    price_htg: Decimal
    price_usd: Decimal
    pushed: bool
    push_error: str
    first_login_at: datetime | None
    expires_at: datetime | None
    last_mac: str
    bound_mac: str
    bytes_in: int
    bytes_out: int
    uptime_seconds: int
    created_at: datetime


class BatchOut(ORM):
    id: int
    plan_id: int
    router_id: int
    reseller_id: int | None
    quantity: int
    prefix: str
    code_length: int
    charset: str
    same_password: bool
    note: str
    pushed_count: int
    created_at: datetime


class BatchResult(BaseModel):
    batch: BatchOut
    errors: list[str]


class Page(BaseModel):
    items: list
    total: int
    page: int
    size: int


# --- Sessions / sales / payments -----------------------------------------------
class SessionOut(BaseModel):
    router_id: int
    router_name: str
    id: str
    user: str
    address: str
    mac: str
    uptime_seconds: int
    bytes_in: int
    bytes_out: int
    plan_name: str = ""
    expires_at: datetime | None = None


class SaleOut(ORM):
    id: int
    voucher_id: int | None
    plan_id: int | None
    router_id: int | None
    reseller_id: int | None
    channel: str
    amount_htg: Decimal
    amount_usd: Decimal
    commission_htg: Decimal
    created_at: datetime


class PaymentOut(ORM):
    id: int
    provider: str
    order_id: str
    status: PaymentStatus
    amount: Decimal
    currency: str
    plan_id: int
    router_id: int
    voucher_id: int | None
    payer_phone: str
    provider_reference: str
    discount: Decimal = Decimal("0")
    created_at: datetime
    completed_at: datetime | None


class BuyIn(BaseModel):
    router_id: int
    plan_id: int
    provider: str
    currency: str = Field(default="HTG", pattern=r"^(HTG|USD)$")
    phone: str = ""


TokenOut.model_rebuild()
