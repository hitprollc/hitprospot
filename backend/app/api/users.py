from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import admin_only
from ..models import Role, User
from ..schemas import UserIn, UserOut
from ..security import hash_password
from ..services.audit import audit

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    return db.execute(select(User).order_by(User.id)).scalars().all()


@router.post("", response_model=UserOut, status_code=201)
def create_user(data: UserIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    if not data.password:
        raise HTTPException(422, "Mot de passe requis (8 caractères min.)")
    if data.role == Role.reseller and not data.reseller_id:
        raise HTTPException(422, "Un compte revendeur doit être lié à un revendeur")
    u = User(**data.model_dump(exclude={"password"}), password_hash=hash_password(data.password))
    db.add(u)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Cet e-mail existe déjà")
    audit(db, me, "create", "user", u.id, email=u.email)
    db.commit()
    return u


@router.put("/{user_id}", response_model=UserOut)
def update_user(user_id: int, data: UserIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404)
    old_role, old_active = u.role, u.is_active
    for k, v in data.model_dump(exclude={"password"}).items():
        setattr(u, k, v)
    if data.role == Role.reseller and not data.reseller_id:
        db.rollback()
        raise HTTPException(422, "Un compte revendeur doit être lié à un revendeur")
    if data.password:
        u.password_hash = hash_password(data.password)
        u.failed_logins, u.locked_until = 0, None
    if data.password or u.role != old_role or u.is_active != old_active:
        u.token_version = (u.token_version or 0) + 1  # révoque les jetons existants
    if u.id == me.id and (not u.is_active or u.role != me.role):
        db.rollback()
        raise HTTPException(400, "Vous ne pouvez pas vous désactiver ou changer votre propre rôle")
    audit(db, me, "update", "user", u.id)
    db.commit()
    return u


@router.post("/{user_id}/reset-2fa", response_model=UserOut)
def reset_2fa(user_id: int, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    """Téléphone perdu : l'administrateur retire la double authentification d'un autre compte."""
    from ..services import totp

    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404)
    if u.id == me.id:
        raise HTTPException(400, "Utilisez vos codes de secours, ou la commande reset-2fa sur le serveur")
    totp.disable(u)
    u.token_version = (u.token_version or 0) + 1
    audit(db, me, "mfa_reset", "user", u.id)
    db.commit()
    return u


@router.delete("/{user_id}", status_code=204)
def delete_user(user_id: int, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    if user_id == me.id:
        raise HTTPException(400, "Impossible de supprimer votre propre compte")
    u = db.get(User, user_id)
    if u:
        db.delete(u)
        audit(db, me, "delete", "user", user_id)
        db.commit()
