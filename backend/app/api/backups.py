"""Sauvegardes chiffrées : liste, lancement manuel, téléchargement, vérification d'intégrité."""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import admin_only
from ..models import BackupRun, User
from ..security import verify_password
from ..services import backups as svc
from ..services import integrations
from ..services.audit import audit
from ..services.ratelimit import Limiter

router = APIRouter(prefix="/api/backups", tags=["backups"])
verify_limiter = Limiter(max_hits=5, window=900)  # phrase secrète : pas de force brute


class DeleteIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)


class VerifyIn(BaseModel):
    passphrase: str = Field(min_length=1, max_length=500)


def _out(r: BackupRun) -> dict:
    return {"id": r.id, "created_at": r.created_at, "finished_at": r.finished_at, "kind": r.kind, "status": r.status,
            "filename": r.filename, "size_bytes": r.size_bytes, "sha256": r.sha256, "local": bool(r.local_path),
            "s3_key": r.s3_key, "error": r.error, "details": r.details or {}}


@router.get("")
def list_backups(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    conf = integrations.get(db, "backup")
    runs = db.execute(select(BackupRun).order_by(BackupRun.created_at.desc()).limit(60)).scalars().all()
    return {"passphrase_set": bool(conf.get("passphrase")), "s3_configured": svc.s3_configured(conf),
            "dir": str(svc.backup_dir()), "runs": [_out(r) for r in runs]}


@router.post("/run")
def run_now(db: Session = Depends(get_db), me: User = Depends(admin_only)):
    if db.execute(select(BackupRun.id).where(BackupRun.status == "running")).first():
        raise HTTPException(409, "Une sauvegarde est déjà en cours")
    r = svc.run_backup(db, "manual", me)
    audit(db, me, "backup_run", "backup", r.id, status=r.status)
    db.commit()
    return _out(r)


def _file(db: Session, backup_id: int) -> tuple[BackupRun, Path]:
    r = db.get(BackupRun, backup_id)
    if not r or not r.local_path:
        raise HTTPException(404, "Archive absente du serveur (supprimée par la rétention ?)")
    p = Path(r.local_path)
    if p.parent != svc.backup_dir() or not svc.NAME_RE.match(p.name) or not p.is_file():
        raise HTTPException(404, "Archive introuvable")
    return r, p


@router.get("/{backup_id}/download")
def download(backup_id: int, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    r, p = _file(db, backup_id)
    audit(db, me, "backup_download", "backup", r.id)
    db.commit()
    return FileResponse(p, media_type="application/octet-stream", filename=r.filename)


@router.post("/{backup_id}/verify")
def verify(backup_id: int, data: VerifyIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    """Déchiffre l'archive et contrôle l'empreinte de chaque fichier, sans rien restaurer."""
    key = str(me.id)
    if not verify_limiter.allow(key):
        raise HTTPException(429, "Trop d'essais, réessayez dans 15 minutes")
    r, p = _file(db, backup_id)
    try:
        manifest, files = svc.open_archive(p.read_bytes(), data.passphrase)
    except svc.BackupError as e:
        verify_limiter.hit(key)
        raise HTTPException(400, str(e))
    audit(db, me, "backup_verify", "backup", r.id)
    db.commit()
    return {"ok": True, "created_at": manifest.get("created_at"), "revision": manifest.get("alembic_revision"),
            "files": {n: m["size"] for n, m in manifest["files"].items() if n != "secret_key.txt"},
            "secret_key_included": "secret_key.txt" in files, "routers": manifest.get("routers", {})}


@router.post("/{backup_id}/delete", status_code=204)
def delete(backup_id: int, data: DeleteIn, db: Session = Depends(get_db), me: User = Depends(admin_only)):
    r = db.get(BackupRun, backup_id)
    if not r:
        return
    if not verify_password(data.password, me.password_hash):
        raise HTTPException(403, "Mot de passe incorrect")
    if r.local_path:
        p = Path(r.local_path)
        if p.parent == svc.backup_dir() and svc.NAME_RE.match(p.name):
            p.unlink(missing_ok=True)
    audit(db, me, "backup_delete", "backup", r.id, filename=r.filename)
    db.delete(r)
    db.commit()
