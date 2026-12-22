from datetime import timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import current_user
from ..models import User, utcnow
from ..schemas import LoginIn, PasswordChange, ProfileUpdate, TokenOut, UserOut
from ..security import (DUMMY_HASH, create_access_token, create_mfa_token, decode_mfa_token, hash_password,
                        verify_password)
from ..services import totp
from ..services.audit import audit
from ..services.ratelimit import Limiter, ip_login_limiter, login_limiter

router = APIRouter(prefix="/api/auth", tags=["auth"])
mfa_limiter = Limiter(max_hits=6, window=600)  # codes 2FA faux par compte


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _fail(db: Session, user: User, ip: str, action: str = "login_failed") -> None:
    """Échec (mot de passe ou code 2FA) : compteur en base et verrouillage progressif."""
    s = get_settings()
    user.failed_logins = (user.failed_logins or 0) + 1
    if user.failed_logins >= s.login_max_failures:
        # durée doublée à chaque nouvelle série d'échecs (plafond 24 h)
        factor = 2 ** min((user.failed_logins - s.login_max_failures) // s.login_max_failures, 6)
        user.locked_until = utcnow() + timedelta(minutes=min(s.login_lock_minutes * factor, 1440))
        audit(db, None, "account_locked", "user", user.id, ip=ip, failures=user.failed_logins)
    audit(db, None, action, "user", user.id, ip=ip)
    db.commit()


def _success(db: Session, user: User, ip: str) -> TokenOut:
    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = utcnow()
    audit(db, user, "login", "user", user.id, ip=ip)
    db.commit()
    return TokenOut(access_token=create_access_token(user.id, user.role.value, user.token_version or 0),
                    user=UserOut.model_validate(user))


def _login(db: Session, email: str, password: str, ip: str) -> TokenOut:
    """Connexion avec trois protections contre la force brute :
    - limite par IP (toutes adresses e-mail confondues),
    - limite par couple IP + e-mail,
    - verrouillage du compte en base (partagé entre les processus) après N échecs.
    """
    email = (email or "").strip().lower()[:255]
    key = f"{ip}:{email}"
    if not ip_login_limiter.allow(ip) or not login_limiter.allow(key):
        raise HTTPException(429, "Trop de tentatives, réessayez dans quelques minutes")
    user = db.execute(select(User).where(func.lower(User.email) == email)).scalar_one_or_none()
    if user and user.locked_until and _aware(user.locked_until) > utcnow():
        verify_password(password, DUMMY_HASH)
        ip_login_limiter.hit(ip)
        raise HTTPException(429, "Compte temporairement verrouillé après plusieurs échecs, réessayez plus tard")
    ok = verify_password(password, user.password_hash if user else DUMMY_HASH)
    if not user or not user.is_active or not ok:
        login_limiter.hit(key)
        ip_login_limiter.hit(ip)
        if user:
            _fail(db, user, ip)
        raise HTTPException(401, "Identifiants invalides")
    login_limiter.reset(key)
    if user.totp_enabled:
        return TokenOut(mfa_required=True, mfa_token=create_mfa_token(user.id, user.token_version or 0))
    return _success(db, user, ip)


@router.post("/login", response_model=TokenOut)
def login(data: LoginIn, request: Request, db: Session = Depends(get_db)):
    return _login(db, data.email, data.password, request.client.host if request.client else "?")


@router.post("/token", response_model=TokenOut, include_in_schema=False)
def token(form: OAuth2PasswordRequestForm = Depends(), request: Request = None, db: Session = Depends(get_db)):
    return _login(db, form.username, form.password, request.client.host if request and request.client else "?")


class MfaLoginIn(BaseModel):
    mfa_token: str
    code: str = Field(min_length=6, max_length=20)


@router.post("/login/2fa", response_model=TokenOut)
def login_2fa(data: MfaLoginIn, request: Request, db: Session = Depends(get_db)):
    """Deuxième étape : code de l'application d'authentification (ou code de secours)."""
    ip = request.client.host if request.client else "?"
    try:
        payload = decode_mfa_token(data.mfa_token)
    except jwt.PyJWTError:
        raise HTTPException(401, "Session de connexion expirée, recommencez")
    user = db.get(User, int(payload["sub"]))
    if not user or not user.is_active or not user.totp_enabled or int(payload.get("tv", 0)) != (user.token_version or 0):
        raise HTTPException(401, "Session de connexion expirée, recommencez")
    key = f"mfa:{user.id}"
    if not mfa_limiter.allow(key) or not ip_login_limiter.allow(ip) or (
            user.locked_until and _aware(user.locked_until) > utcnow()):
        raise HTTPException(429, "Trop de tentatives, réessayez dans quelques minutes")
    before = totp.recovery_left(user)
    if not totp.verify(user, data.code):
        mfa_limiter.hit(key)
        ip_login_limiter.hit(ip)
        _fail(db, user, ip, "mfa_failed")
        raise HTTPException(401, "Code de vérification incorrect")
    mfa_limiter.reset(key)
    if totp.recovery_left(user) < before:
        audit(db, user, "mfa_recovery_used", "user", user.id, ip=ip, left=totp.recovery_left(user))
    return _success(db, user, ip)


# --- Activation / désactivation par l'utilisateur ------------------------------------------
class PasswordIn(BaseModel):
    password: str


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class DisableIn(BaseModel):
    password: str
    code: str = Field(min_length=6, max_length=20)


def _check_password(user: User, password: str) -> None:
    if not verify_password(password, user.password_hash):
        raise HTTPException(400, "Mot de passe incorrect")


@router.get("/2fa")
def mfa_status(user: User = Depends(current_user)):
    return {"enabled": user.totp_enabled, "recovery_left": totp.recovery_left(user) if user.totp_enabled else 0}


@router.post("/2fa/setup")
def mfa_setup(data: PasswordIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Génère un nouveau secret (la 2FA n'est active qu'après confirmation d'un code)."""
    if user.totp_enabled:
        raise HTTPException(400, "Double authentification déjà active : désactivez-la d'abord")
    _check_password(user, data.password)
    secret = totp.start_setup(user)
    db.commit()
    u = totp.uri(secret, user.email)
    return {"secret": secret, "uri": u, "qr_svg": totp.qr_svg(u)}


@router.post("/2fa/enable")
def mfa_enable(data: CodeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.totp_enabled or not user.totp_secret:
        raise HTTPException(400, "Lancez d'abord la configuration")
    if not totp.verify(user, data.code, allow_recovery=False):
        raise HTTPException(400, "Code incorrect : vérifiez l'heure du téléphone")
    user.totp_enabled = True
    codes = totp.new_recovery_codes(user)
    user.token_version = (user.token_version or 0) + 1  # les autres sessions doivent se reconnecter avec la 2FA
    audit(db, user, "mfa_enabled", "user", user.id)
    db.commit()
    return {"recovery_codes": codes,
            "access_token": create_access_token(user.id, user.role.value, user.token_version)}


@router.post("/2fa/recovery-codes")
def mfa_new_recovery(data: DisableIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not user.totp_enabled:
        raise HTTPException(400, "Double authentification inactive")
    _check_password(user, data.password)
    if not totp.verify(user, data.code, allow_recovery=False):
        raise HTTPException(400, "Code incorrect")
    codes = totp.new_recovery_codes(user)
    audit(db, user, "mfa_recovery_regenerated", "user", user.id)
    db.commit()
    return {"recovery_codes": codes}


@router.post("/2fa/disable", status_code=204)
def mfa_disable(data: DisableIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not user.totp_enabled:
        return None
    _check_password(user, data.password)
    if not totp.verify(user, data.code):
        raise HTTPException(400, "Code incorrect")
    totp.disable(user)
    audit(db, user, "mfa_disabled", "user", user.id)
    db.commit()
    return None


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.patch("/me", response_model=UserOut)
def update_me(data: ProfileUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if data.full_name is not None:
        user.full_name = data.full_name
    if data.language in ("fr", "en", "ht"):
        user.language = data.language
    db.commit()
    return user


@router.post("/password", status_code=204)
def change_password(data: PasswordChange, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(data.current_password, user.password_hash):
        raise HTTPException(400, "Mot de passe actuel incorrect")
    user.password_hash = hash_password(data.new_password)
    user.token_version = (user.token_version or 0) + 1  # déconnecte les autres sessions
    audit(db, user, "password_change", "user", user.id)
    db.commit()
    return None
