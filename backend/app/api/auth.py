from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user
from datetime import timedelta

from ..config import get_settings
from ..models import User, utcnow
from ..schemas import LoginIn, PasswordChange, ProfileUpdate, TokenOut, UserOut
from ..security import DUMMY_HASH, create_access_token, hash_password, verify_password
from ..services.audit import audit
from ..services.ratelimit import ip_login_limiter, login_limiter

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _aware(dt):
    from datetime import timezone

    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _login(db: Session, email: str, password: str, ip: str) -> TokenOut:
    """Connexion avec trois protections contre la force brute :
    - limite par IP (toutes adresses e-mail confondues),
    - limite par couple IP + e-mail,
    - verrouillage du compte en base (partagé entre les processus) après N échecs.
    """
    s = get_settings()
    email = (email or "").strip().lower()[:255]
    key = f"{ip}:{email}"
    if not ip_login_limiter.allow(ip) or not login_limiter.allow(key):
        raise HTTPException(429, "Trop de tentatives, réessayez dans quelques minutes")
    user = db.execute(select(User).where(func.lower(User.email) == email)).scalar_one_or_none()
    now = utcnow()
    if user and user.locked_until and _aware(user.locked_until) > now:
        verify_password(password, DUMMY_HASH)
        ip_login_limiter.hit(ip)
        raise HTTPException(429, "Compte temporairement verrouillé après plusieurs échecs, réessayez plus tard")
    ok = verify_password(password, user.password_hash if user else DUMMY_HASH)
    if not user or not user.is_active or not ok:
        login_limiter.hit(key)
        ip_login_limiter.hit(ip)
        if user:
            user.failed_logins = (user.failed_logins or 0) + 1
            if user.failed_logins >= s.login_max_failures:
                # durée doublée à chaque nouvelle série d'échecs (plafond 24 h)
                factor = 2 ** min((user.failed_logins - s.login_max_failures) // s.login_max_failures, 6)
                user.locked_until = now + timedelta(minutes=min(s.login_lock_minutes * factor, 1440))
                audit(db, None, "account_locked", "user", user.id, ip=ip, failures=user.failed_logins)
            audit(db, None, "login_failed", "user", user.id, ip=ip)
            db.commit()
        raise HTTPException(401, "Identifiants invalides")
    login_limiter.reset(key)
    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now
    audit(db, user, "login", "user", user.id, ip=ip)
    db.commit()
    return TokenOut(access_token=create_access_token(user.id, user.role.value, user.token_version or 0),
                    user=UserOut.model_validate(user))


@router.post("/login", response_model=TokenOut)
def login(data: LoginIn, request: Request, db: Session = Depends(get_db)):
    return _login(db, data.email, data.password, request.client.host if request.client else "?")


@router.post("/token", response_model=TokenOut, include_in_schema=False)
def token(form: OAuth2PasswordRequestForm = Depends(), request: Request = None, db: Session = Depends(get_db)):
    return _login(db, form.username, form.password, request.client.host if request and request.client else "?")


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
