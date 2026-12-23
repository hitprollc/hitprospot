"""Paramètres applicatifs modifiables depuis le tableau de bord (table settings)."""
from typing import Any

from sqlalchemy.orm import Session

from ..models import Setting

DEFAULTS: dict[str, Any] = {
    "company": {
        "name": "HitProSpot",
        "phone": "",
        "whatsapp": "",
        "address": "Haïti",
        "logo_url": "",
    },
    "currency": {
        "default": "HTG",  # devise affichée par défaut
        "usd_to_htg": 132.0,  # taux de change indicatif
    },
    "portal": {
        "title": "HitProSpot Wi-Fi",
        "primary_color": "#4f46e5",
        "accent_color": "#22d3ee",
        "background": "gradient",
        "logo_url": "",
        "default_language": "fr",
        "welcome": {
            "fr": "Bienvenue ! Entrez votre code Wi-Fi pour vous connecter.",
            "en": "Welcome! Enter your Wi-Fi code to get online.",
            "ht": "Byenveni ! Antre kòd Wi-Fi ou pou w konekte.",
        },
        "show_plans": True,
        "online_payment": False,
        "support_phone": "",
        "same_password": True,
    },
    "voucher": {"default_length": 6, "default_charset": "digits", "ticket_footer": "Merci / Mèsi !"},
    "tickets": {
        "title": "",  # vide = titre du portail
        "instructions": {
            "fr": "1. Connectez-vous au Wi-Fi. 2. Scannez le QR code ou entrez le code.",
            "en": "1. Join the Wi-Fi. 2. Scan the QR code or type the code.",
            "ht": "1. Konekte sou Wi-Fi a. 2. Eskane kòd QR a oswa tape kòd la.",
        },
        "show_qr": True,
        "show_price": True,
        "show_duration": True,
        "show_speed": True,
        "a4_columns": 4,
        "format": "a4",  # a4 | 58 | 80
    },
    "notifications": {
        "enabled": False,
        "router_down": True,
        "router_down_minutes": 5,  # délai avant alerte (évite les fausses alertes)
        "router_up": True,
        "saturation": True,
        "saturation_cpu": 90,  # % CPU du routeur
        "saturation_clients": 0,  # nombre de clients connectés (0 = désactivé)
        "saturation_cooldown_minutes": 60,
        "daily_report": True,
        "daily_report_hour": 21,  # heure locale (Port-au-Prince)
        "customer_codes": False,  # envoyer le code (ou le renouvellement) au client après paiement en ligne
    },
    # Code utilisable sur tous les sites : transféré avec le temps et les données qui restent
    "roaming": {"enabled": False},
    "client_app": {
        "enabled": True,  # application client (PWA) servie sur /app
        "expiry_warning_minutes": 15,  # alerte push avant l'expiration (0 = désactivée)
        "support_whatsapp": "",  # numéro affiché dans l'application (bouton « Écrire sur WhatsApp »)
        "android_package": "",  # application Play Store (TWA) : nom du paquet, ex. ht.hitprospot.wifi
        "android_sha256": "",  # empreintes SHA-256 du certificat de signature (séparées par des virgules)
    },
    "backups": {
        "enabled": True,
        "hour": 3,  # heure d'Haïti
        "local_retention_days": 14,
        "s3_enabled": False,
        "s3_retention_days": 30,
        "include_routers": True,  # export /export de chaque MikroTik
        "include_secret_key": True,  # HPS_SECRET_KEY dans l'archive chiffrée (restauration complète)
    },
    "bandwidth": {
        "routers": {},  # {router_id: {down_mbps, up_mbps, headroom_pct, target, max_limit, applied_at}}
    },
    "wan": {
        "retention_days": 30,  # historique des mesures WAN
        "ping_count": 3,
        "speedtest_url": "https://speed.cloudflare.com/__down?bytes=25000000",  # 25 Mo
        "speedtest_timeout": 60,
    },
    "payments": {
        "moncash_enabled": False,
        "natcash_enabled": False,
        "stripe_enabled": False,
        "paypal_enabled": False,
        "cashapp_enabled": False,
        "zelle_enabled": False,
        "demo_enabled": True,
    },
}


def get_setting(db: Session, key: str) -> Any:
    row = db.get(Setting, key)
    default = DEFAULTS.get(key)
    if row is None:
        return default
    if isinstance(default, dict) and isinstance(row.value, dict):
        merged = {**default, **row.value}
        return merged
    return row.value


def set_setting(db: Session, key: str, value: Any) -> Any:
    row = db.get(Setting, key)
    if row is None:
        row = Setting(key=key, value=value)
        db.add(row)
    else:
        row.value = value
    db.commit()
    return get_setting(db, key)


def all_settings(db: Session) -> dict[str, Any]:
    return {k: get_setting(db, k) for k in DEFAULTS}
