from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user
from ..models import User, utcnow
from ..schemas import LoginIn, PasswordChange, ProfileUpdate, TokenOut, UserOut
from ..security import create_access_token, hash_password, verify_password
from ..services.audit import audit
from ..services.ratelimit import login_limiter

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _login(db: Session, email: str, password: str, ip: str) -> TokenOut:
    key = f"{ip}:{email.lower()}"
    if not login_limiter.allow(key):
        raise HTTPException(429, "Trop de tentatives, réessayez dans quelques minutes")
    user = db.execute(select(User).where(func.lower(User.email) == email.lower())).scalar_one_or_none()
    if not user or not user.is_active or not verify_password(password, user.password_hash):
        login_limiter.hit(key)
        raise HTTPException(401, "Identifiants invalides")
    login_limiter.reset(key)
    user.last_login_at = utcnow()
    audit(db, user, "login", "user", user.id, ip=ip)
    db.commit()
    return TokenOut(access_token=create_access_token(user.id, user.role.value), user=UserOut.model_validate(user))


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
    audit(db, user, "password_change", "user", user.id)
    db.commit()
