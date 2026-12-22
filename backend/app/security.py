import base64
import hashlib
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings

ALGO = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode()[:72], bcrypt.gensalt()).decode()


# Hachage factice : vérifié quand l'e-mail n'existe pas, pour que la durée de réponse
# ne révèle pas si un compte existe.
DUMMY_HASH = bcrypt.hashpw(b"hitprospot-dummy-password", bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode()[:72], hashed.encode())
    except ValueError:
        return False


def create_access_token(user_id: int, role: str, token_version: int = 0) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "role": role, "tv": token_version, "iat": now,
               "exp": now + timedelta(minutes=s.access_token_minutes)}
    return jwt.encode(payload, s.secret_key, algorithm=ALGO)


def decode_access_token(token: str) -> dict:
    payload = jwt.decode(token, get_settings().secret_key, algorithms=[ALGO])
    if payload.get("typ"):
        raise jwt.InvalidTokenError("jeton intermédiaire")  # le jeton 2FA n'ouvre pas l'API
    return payload


MFA_MINUTES = 5


def create_mfa_token(user_id: int, token_version: int = 0) -> str:
    """Jeton court émis après le mot de passe, échangé contre un jeton d'accès avec le code 2FA."""
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": str(user_id), "typ": "mfa", "tv": token_version, "iat": now,
                       "exp": now + timedelta(minutes=MFA_MINUTES)}, get_settings().secret_key, algorithm=ALGO)


def decode_mfa_token(token: str) -> dict:
    payload = jwt.decode(token, get_settings().secret_key, algorithms=[ALGO])
    if payload.get("typ") != "mfa":
        raise jwt.InvalidTokenError("pas un jeton 2FA")
    return payload


def _fernet() -> Fernet:
    digest = hashlib.sha256(("hps-secrets:" + get_settings().secret_key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode() if value else ""


def decrypt_secret(value: str) -> str:
    if not value:
        return ""
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        return ""
