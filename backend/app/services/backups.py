"""Sauvegardes chiffrées (module 8).

Archive .hpsb = tar.gz {manifest.json, database.dump|database.sqlite, routers/<nom>.rsc,
secret_key.txt} chiffré en AES-256-GCM avec une clé dérivée (scrypt) de la phrase secrète de
sauvegarde. La phrase n'est jamais stockée en clair (chiffrée par HPS_SECRET_KEY dans les
intégrations) et doit être conservée hors du serveur : elle seule permet de relire une archive
sur une nouvelle machine.

La restauration se fait en ligne de commande, services arrêtés (python -m app.cli restore).
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from ..config import get_settings
from ..mikrotik.base import RouterError
from ..models import BackupRun, Router, User, utcnow
from . import integrations
from .settings_store import get_setting

log = logging.getLogger("hitprospot.backups")
MAGIC = b"HPSBAK1\n"
HAITI = ZoneInfo("America/Port-au-Prince")
MIN_PASSPHRASE = 12
NAME_RE = re.compile(r"^hitprospot-\d{8}-\d{6}-\d+\.hpsb$")


class BackupError(Exception):
    pass


# -- chiffrement ------------------------------------------------------------------
def _key(passphrase: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(passphrase.encode())


def encrypt(data: bytes, passphrase: str) -> bytes:
    salt, nonce = os.urandom(16), os.urandom(12)
    return MAGIC + salt + nonce + AESGCM(_key(passphrase, salt)).encrypt(nonce, data, MAGIC)


def decrypt(blob: bytes, passphrase: str) -> bytes:
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 28:
        raise BackupError("fichier qui n'est pas une sauvegarde HitProSpot")
    salt, nonce = blob[len(MAGIC):len(MAGIC) + 16], blob[len(MAGIC) + 16:len(MAGIC) + 28]
    try:
        return AESGCM(_key(passphrase, salt)).decrypt(nonce, blob[len(MAGIC) + 28:], MAGIC)
    except Exception:  # InvalidTag : mauvaise phrase ou fichier altéré
        raise BackupError("phrase secrète incorrecte ou archive altérée")


def check_passphrase(p: str) -> None:
    if len(p) < MIN_PASSPHRASE:
        raise ValueError(f"la phrase secrète doit contenir au moins {MIN_PASSPHRASE} caractères")


# -- base de données ----------------------------------------------------------------
def _pg_env(url) -> tuple[list[str], dict]:
    env = {**os.environ, "PGPASSWORD": url.password or ""}
    args = ["-h", url.host or "localhost", "-p", str(url.port or 5432), "-U", url.username or "postgres"]
    return args, env


def dump_database(dst: Path) -> str:
    """Écrit la base dans dst ; renvoie le nom de fichier dans l'archive."""
    url = make_url(get_settings().database_url)
    if url.get_backend_name() == "sqlite":
        src = sqlite3.connect(url.database)
        out = sqlite3.connect(dst)
        with out:
            src.backup(out)
        src.close()
        out.close()
        return "database.sqlite"
    if not shutil.which("pg_dump"):
        raise BackupError("pg_dump introuvable (paquet postgresql-client)")
    args, env = _pg_env(url)
    res = subprocess.run(["pg_dump", *args, "-Fc", "--no-owner", "-f", str(dst), url.database],
                         env=env, capture_output=True, text=True, timeout=1800)
    if res.returncode:
        raise BackupError(f"pg_dump : {res.stderr.strip()[-500:]}")
    return "database.dump"


def _revision(db: Session) -> str | None:
    try:
        return db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception:
        db.rollback()
        return None


# -- création -----------------------------------------------------------------------
def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_archive(db: Session, cfg: dict) -> tuple[bytes, dict]:
    files: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "db"
        name = dump_database(p)
        files[name] = p.read_bytes()
    routers: dict[str, str] = {}
    if cfg.get("include_routers", True):
        from ..mikrotik.factory import get_driver

        for r in db.execute(select(Router).where(Router.is_enabled.is_(True))).scalars():
            safe = re.sub(r"[^\w.-]", "_", r.name)[:60] or f"routeur{r.id}"
            try:
                drv = get_driver(db, r)
                try:
                    files[f"routers/{r.id}-{safe}.rsc"] = drv.export_config().encode()
                finally:
                    drv.close()
                routers[r.name] = "ok"
            except (RouterError, Exception) as e:  # un routeur injoignable n'empêche pas la sauvegarde
                routers[r.name] = f"erreur : {e}"[:300]
    if cfg.get("include_secret_key", True):
        files["secret_key.txt"] = get_settings().secret_key.encode()
    manifest = {
        "format": 1, "created_at": utcnow().isoformat(), "alembic_revision": _revision(db),
        "database": next(n for n in files if n.startswith("database.")),
        "files": {n: {"sha256": _sha(d), "size": len(d)} for n, d in files.items()},
        "routers": routers,
    }
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for n, d in {"manifest.json": json.dumps(manifest, indent=2).encode(), **files}.items():
            info = tarfile.TarInfo(n)
            info.size, info.mtime, info.mode = len(d), int(utcnow().timestamp()), 0o600
            tar.addfile(info, io.BytesIO(d))
    return buf.getvalue(), manifest


def open_archive(blob: bytes, passphrase: str) -> tuple[dict, dict[str, bytes]]:
    """Déchiffre et vérifie l'intégrité de chaque fichier. Renvoie (manifest, fichiers)."""
    raw = decrypt(blob, passphrase)
    files: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        for m in tar.getmembers():
            if not m.isfile() or m.name.startswith("/") or ".." in m.name:
                raise BackupError(f"entrée suspecte dans l'archive : {m.name}")
            files[m.name] = tar.extractfile(m).read()
    manifest = json.loads(files.pop("manifest.json", b"{}") or b"{}")
    for n, meta in (manifest.get("files") or {}).items():
        if n not in files or _sha(files[n]) != meta["sha256"]:
            raise BackupError(f"fichier {n} manquant ou corrompu")
    return manifest, files


def s3_client(conf: dict):
    import boto3

    return boto3.client("s3", endpoint_url=conf.get("s3_endpoint") or None, region_name=conf.get("s3_region") or None,
                        aws_access_key_id=conf.get("s3_access_key"), aws_secret_access_key=conf.get("s3_secret_key"))


def s3_configured(conf: dict) -> bool:
    return bool(conf.get("s3_bucket") and conf.get("s3_access_key") and conf.get("s3_secret_key"))


def backup_dir() -> Path:
    return Path(get_settings().backup_dir)


def run_backup(db: Session, kind: str = "auto", user: User | None = None) -> BackupRun:
    cfg = get_setting(db, "backups")
    conf = integrations.get(db, "backup")
    run = BackupRun(kind=kind, user_id=user.id if user else None)
    db.add(run)
    db.commit()
    try:
        if not conf.get("passphrase"):
            raise BackupError("phrase secrète de sauvegarde non configurée (Intégrations > Sauvegardes)")
        data, manifest = build_archive(db, cfg)
        blob = encrypt(data, conf["passphrase"])
        now = datetime.now(HAITI)
        run.filename = f"hitprospot-{now:%Y%m%d-%H%M%S}-{run.id}.hpsb"
        run.size_bytes, run.sha256 = len(blob), _sha(blob)
        run.details = {"revision": manifest["alembic_revision"], "routers": manifest["routers"],
                       "database_size": manifest["files"][manifest["database"]]["size"]}
        errors = []
        try:
            d = backup_dir()
            d.mkdir(parents=True, exist_ok=True)
            path = d / run.filename
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(blob)
            run.local_path = str(path)
        except OSError as e:
            errors.append(f"copie locale : {e}")
        if cfg.get("s3_enabled"):
            if not s3_configured(conf):
                errors.append("S3 activé mais non configuré")
            else:
                key = f"{conf.get('s3_prefix') or ''}{run.filename}"
                try:
                    s3_client(conf).put_object(Bucket=conf["s3_bucket"], Key=key, Body=blob,
                                               ContentType="application/octet-stream")
                    run.s3_key = key
                except Exception as e:  # botocore : réseau, droits, compartiment
                    errors.append(f"S3 : {e}"[:500])
        if not (run.local_path or run.s3_key):
            raise BackupError(" ; ".join(errors))
        bad_routers = [n for n, s in manifest["routers"].items() if s != "ok"]
        run.status = "partial" if errors or bad_routers else "ok"
        run.error = " ; ".join(errors + [f"{n} : {manifest['routers'][n]}" for n in bad_routers])
    except (BackupError, OSError, subprocess.SubprocessError) as e:
        db.rollback()
        run.status, run.error = "failed", str(e)[:1000]
        log.error("sauvegarde échouée : %s", e)
    run.finished_at = utcnow()
    db.commit()
    try:
        apply_retention(db, cfg, conf)
    except Exception as e:  # la rétention ne doit pas marquer la sauvegarde en échec
        log.warning("rétention des sauvegardes : %s", e)
    return run


def apply_retention(db: Session, cfg: dict, conf: dict) -> dict:
    """Supprime les archives plus anciennes que la rétention ; garde toujours la plus récente réussie."""
    removed = {"local": 0, "s3": 0}
    now = utcnow()
    runs = db.execute(select(BackupRun).where(BackupRun.status.in_(["ok", "partial"]))
                      .order_by(BackupRun.created_at.desc())).scalars().all()
    if not runs:
        return removed
    newest = runs[0].id
    local_limit = now - timedelta(days=max(1, int(cfg.get("local_retention_days", 14))))
    s3_limit = now - timedelta(days=max(1, int(cfg.get("s3_retention_days", 30))))
    s3 = None
    for r in runs:
        if r.id == newest:
            continue
        created = r.created_at if r.created_at.tzinfo else r.created_at.replace(tzinfo=timezone.utc)
        if r.local_path and created < local_limit:
            p = Path(r.local_path)
            if p.parent == backup_dir() and NAME_RE.match(p.name):
                p.unlink(missing_ok=True)
            r.local_path = ""
            removed["local"] += 1
        if r.s3_key and created < s3_limit and s3_configured(conf):
            s3 = s3 or s3_client(conf)
            s3.delete_object(Bucket=conf["s3_bucket"], Key=r.s3_key)
            r.s3_key = ""
            removed["s3"] += 1
    db.commit()
    return removed


def maybe_run_scheduled(db: Session, now: datetime | None = None) -> BackupRun | None:
    """Appelé par le worker : une sauvegarde automatique par jour, à l'heure choisie (heure d'Haïti)."""
    cfg = get_setting(db, "backups")
    if not cfg.get("enabled") or not integrations.get(db, "backup").get("passphrase"):
        return None
    local = (now or utcnow()).astimezone(HAITI)
    if local.hour < int(cfg.get("hour", 3)):
        return None
    start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    done = db.execute(select(BackupRun.id).where(BackupRun.kind == "auto", BackupRun.created_at >= start)).first()
    return None if done else run_backup(db, "auto")


# -- restauration (CLI, services arrêtés) ------------------------------------------------
def restore(blob: bytes, passphrase: str, known_revisions: set[str]) -> dict:
    manifest, files = open_archive(blob, passphrase)
    rev = manifest.get("alembic_revision")
    if rev and rev not in known_revisions:
        raise BackupError(f"sauvegarde créée par une version plus récente (révision {rev}) : mettez à jour HitProSpot d'abord")
    url = make_url(get_settings().database_url)
    name = manifest["database"]
    if name == "database.sqlite":
        if url.get_backend_name() != "sqlite":
            raise BackupError("archive SQLite (développement) : restauration sur PostgreSQL impossible")
        Path(url.database).write_bytes(files[name])
    else:
        if url.get_backend_name() != "postgresql":
            raise BackupError("archive PostgreSQL : base cible PostgreSQL requise")
        with tempfile.NamedTemporaryFile(suffix=".dump") as f:
            f.write(files[name])
            f.flush()
            args, env = _pg_env(url)
            res = subprocess.run(["pg_restore", *args, "-d", url.database, "--clean", "--if-exists", "--no-owner",
                                  "--no-privileges", "--single-transaction", "--exit-on-error", f.name],
                                 env=env, capture_output=True, text=True, timeout=3600)
            if res.returncode:
                raise BackupError(f"pg_restore : {res.stderr.strip()[-800:]}")
    key = files.get("secret_key.txt", b"").decode()
    return {"manifest": manifest, "secret_key_matches": (not key) or key == get_settings().secret_key,
            "secret_key": key, "routers": {n: d for n, d in files.items() if n.startswith("routers/")}}
