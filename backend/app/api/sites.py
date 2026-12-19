from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import staff
from ..models import Site, User
from ..schemas import SiteIn, SiteOut

router = APIRouter(prefix="/api/sites", tags=["sites"])


@router.get("", response_model=list[SiteOut])
def list_sites(db: Session = Depends(get_db), _: User = Depends(staff)):
    return db.execute(select(Site).order_by(Site.name)).scalars().all()


@router.post("", response_model=SiteOut, status_code=201)
def create_site(data: SiteIn, db: Session = Depends(get_db), _: User = Depends(staff)):
    s = Site(**data.model_dump())
    db.add(s)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Ce nom de site existe déjà")
    return s


@router.put("/{site_id}", response_model=SiteOut)
def update_site(site_id: int, data: SiteIn, db: Session = Depends(get_db), _: User = Depends(staff)):
    s = db.get(Site, site_id)
    if not s:
        raise HTTPException(404)
    for k, v in data.model_dump().items():
        setattr(s, k, v)
    db.commit()
    return s


@router.delete("/{site_id}", status_code=204)
def delete_site(site_id: int, db: Session = Depends(get_db), _: User = Depends(staff)):
    s = db.get(Site, site_id)
    if s:
        db.delete(s)
        db.commit()
