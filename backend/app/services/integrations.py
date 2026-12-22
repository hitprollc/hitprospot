"""Intégrations externes configurables depuis le tableau de bord.

Les valeurs saisies dans l'administration sont stockées dans la table `settings`
(clé "integrations") ; les champs secrets y sont chiffrés (Fernet, clé dérivée de
HPS_SECRET_KEY) et ne sont jamais renvoyés en clair par l'API.
Priorité : valeur du tableau de bord > variable d'environnement (.env) > valeur par défaut.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ..config import get_settings
from ..models import Setting
from ..security import decrypt_secret, encrypt_secret

KEY = "integrations"


@dataclass(frozen=True)
class F:
    env: str  # attribut de Settings (variable HPS_...)
    secret: bool = False
    kind: str = "text"  # text | url | int | choice
    choices: tuple[str, ...] = ()


SCHEMA: dict[str, dict[str, F]] = {
    "general": {
        "public_url": F("public_url", kind="url"),
    },
    "moncash": {
        "mode": F("moncash_mode", kind="choice", choices=("sandbox", "live")),
        "client_id": F("moncash_client_id"),
        "client_secret": F("moncash_client_secret", secret=True),
    },
    "natcash": {
        "api_url": F("natcash_api_url", kind="url"),
        "api_key": F("natcash_api_key", secret=True),
        "secret": F("natcash_secret", secret=True),
    },
    "stripe": {
        "secret_key": F("stripe_secret_key", secret=True),
    },
    "paypal": {
        "mode": F("paypal_mode", kind="choice", choices=("sandbox", "live")),
        "client_id": F("paypal_client_id"),
        "client_secret": F("paypal_client_secret", secret=True),
    },
    "cashapp": {
        "mode": F("square_mode", kind="choice", choices=("sandbox", "live")),
        "access_token": F("square_access_token", secret=True),
        "location_id": F("square_location_id"),
    },
    "zelle": {
        "recipient": F("zelle_recipient"),
        "recipient_name": F("zelle_recipient_name"),
        "instructions": F("zelle_instructions"),
    },
    "whatsapp": {
        "phone_number_id": F("whatsapp_phone_number_id"),
        "access_token": F("whatsapp_access_token", secret=True),
        "recipients": F("whatsapp_recipients"),
        "mode": F("whatsapp_mode", kind="choice", choices=("template", "text")),
        "template": F("whatsapp_template"),
        "template_lang": F("whatsapp_template_lang"),
        "api_version": F("whatsapp_api_version"),
    },
    "backup": {
        "passphrase": F("backup_passphrase", secret=True),
        "s3_endpoint": F("backup_s3_endpoint", kind="url"),
        "s3_region": F("backup_s3_region"),
        "s3_bucket": F("backup_s3_bucket"),
        "s3_prefix": F("backup_s3_prefix"),
        "s3_access_key": F("backup_s3_access_key"),
        "s3_secret_key": F("backup_s3_secret_key", secret=True),
    },
    "monitoring": {
        "heartbeat_url": F("heartbeat_url", secret=True, kind="url"),  # contient un jeton
    },
    "wireguard": {
        "endpoint": F("wg_endpoint"),
        "port": F("wg_port", kind="int"),
        "server_public_key": F("wg_server_public_key"),
    },
}


def _stored(db: Session) -> dict:
    row = db.get(Setting, KEY)
    return dict(row.value) if row and isinstance(row.value, dict) else {}


def get(db: Session, name: str) -> dict[str, Any]:
    """Valeurs effectives (secrets déchiffrés) d'une intégration, pour usage interne."""
    s = get_settings()
    stored = _stored(db).get(name, {})
    out: dict[str, Any] = {}
    for field, spec in SCHEMA[name].items():
        if field in stored and stored[field] not in (None, ""):
            v = stored[field]
            out[field] = decrypt_secret(v) if spec.secret else v
        else:
            out[field] = getattr(s, spec.env)
        if spec.kind == "int":
            out[field] = int(out[field] or 0)
    return out


def public_url(db: Session) -> str:
    return str(get(db, "general")["public_url"] or "").rstrip("/")


def public_view(db: Session) -> dict[str, dict[str, Any]]:
    """Vue pour l'administration : secrets masqués, origine de chaque valeur."""
    s = get_settings()
    stored = _stored(db)
    view: dict[str, dict[str, Any]] = {}
    for name, fields in SCHEMA.items():
        view[name] = {}
        for field, spec in fields.items():
            raw = stored.get(name, {}).get(field)
            env_val = getattr(s, spec.env)
            source = "dashboard" if raw not in (None, "") else ("env" if env_val not in (None, "") else "")
            value = (decrypt_secret(raw) if spec.secret else raw) if source == "dashboard" else env_val
            entry: dict[str, Any] = {"source": source, "secret": spec.secret, "kind": spec.kind, "choices": list(spec.choices)}
            if spec.secret:
                entry["is_set"] = bool(value)
                entry["hint"] = f"••••{str(value)[-4:]}" if value and len(str(value)) >= 8 else ("••••" if value else "")
            else:
                entry["value"] = value
            view[name][field] = entry
    return view


def update(db: Session, name: str, values: dict[str, Any]) -> None:
    """Met à jour une intégration.

    Champ absent ou None : inchangé. Chaîne vide : on efface la valeur du tableau de bord
    (retour à la valeur .env). Sinon : enregistré (chiffré si secret).
    """
    if name not in SCHEMA:
        raise KeyError(name)
    row = db.get(Setting, KEY)
    if row is None:
        row = Setting(key=KEY, value={})
        db.add(row)
    data = dict(row.value or {})
    section = dict(data.get(name, {}))
    for field, spec in SCHEMA[name].items():
        if field not in values or values[field] is None:
            continue
        v = values[field]
        if isinstance(v, str):
            v = v.strip()
        if v == "":
            section.pop(field, None)
            continue
        if spec.kind == "int":
            v = int(v)
            if not 0 < v < 65536:
                raise ValueError(f"{field} : port invalide")
        if spec.kind == "choice" and v not in spec.choices:
            raise ValueError(f"{field} : valeur invalide")
        if spec.kind == "url":
            if not str(v).startswith(("http://", "https://")):
                raise ValueError(f"{field} : l'URL doit commencer par http:// ou https://")
            v = str(v).rstrip("/")
        section[field] = encrypt_secret(str(v)) if spec.secret else v
    data[name] = section
    row.value = data
    flag_modified(row, "value")
    db.commit()
