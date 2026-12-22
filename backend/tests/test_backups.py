"""Module 8 : sauvegardes chiffrées."""
import io
import os
import tarfile
from datetime import datetime, timedelta, timezone

import pytest

from app.config import get_settings
from app.models import BackupRun, Plan, Router, RouterDriver
from app.services import backups as svc
from app.services import integrations

PHRASE = "cheval-batterie-agrafe-correct"


@pytest.fixture()
def bdir(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "backup_dir", str(tmp_path / "bk"))
    return tmp_path / "bk"


def setup(db, client):
    r = client.put("/api/integrations/backup", json={"passphrase": "court"})
    assert r.status_code == 422  # phrase trop courte
    assert client.put("/api/integrations/backup", json={"passphrase": PHRASE}).status_code == 200
    view = client.get("/api/integrations").json()["backup"]["passphrase"]
    assert view["is_set"] and "value" not in view and PHRASE not in str(view)  # jamais renvoyée
    db.add(Router(name="Pétion-Ville", driver=RouterDriver.demo))
    db.add(Plan(code="1j", name="1 jour"))
    db.commit()


def test_encrypt_roundtrip_and_tamper():
    blob = svc.encrypt(b"donnees", PHRASE)
    assert blob.startswith(svc.MAGIC) and b"donnees" not in blob
    assert svc.decrypt(blob, PHRASE) == b"donnees"
    with pytest.raises(svc.BackupError):
        svc.decrypt(blob, "mauvaise-phrase-secrete")
    bad = bytearray(blob)
    bad[-1] ^= 1
    with pytest.raises(svc.BackupError):
        svc.decrypt(bytes(bad), PHRASE)


def test_manual_backup_download_verify(client, db, bdir):
    r = client.post("/api/backups/run").json()
    assert r["status"] == "failed" and "phrase secrète" in r["error"]
    setup(db, client)
    r = client.post("/api/backups/run").json()
    assert r["status"] == "ok", r
    files = list(bdir.iterdir())
    assert len(files) == 1 and oct(files[0].stat().st_mode & 0o777) == "0o600"
    raw = files[0].read_bytes()
    assert b"1 jour" not in raw and b"SQLite" not in raw  # chiffré
    d = client.get(f"/api/backups/{r['id']}/download")
    assert d.status_code == 200 and d.content == raw
    assert client.post(f"/api/backups/{r['id']}/verify", json={"passphrase": "faux-faux-faux-faux"}).status_code == 400
    v = client.post(f"/api/backups/{r['id']}/verify", json={"passphrase": PHRASE}).json()
    assert v["ok"] and v["secret_key_included"] and "database.sqlite" in v["files"]
    assert v["routers"] == {"Pétion-Ville": "ok"} and any(n.startswith("routers/") for n in v["files"])
    manifest, inner = svc.open_archive(raw, PHRASE)
    assert inner["secret_key.txt"].decode() == get_settings().secret_key
    assert b"ROUTEUR SIM" in next(v for k, v in inner.items() if k.startswith("routers/"))
    # suppression : mot de passe administrateur exigé
    assert client.post(f"/api/backups/{r['id']}/delete", json={"password": "faux"}).status_code == 403
    assert client.post(f"/api/backups/{r['id']}/delete", json={"password": "secret123"}).status_code == 204
    assert not list(bdir.iterdir())


def test_archive_path_traversal_rejected():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("../evil")
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(svc.BackupError):
        svc.open_archive(svc.encrypt(buf.getvalue(), PHRASE), PHRASE)


def test_s3_upload_and_retention(client, db, bdir, monkeypatch):
    setup(db, client)
    integrations.update(db, "backup", {"s3_bucket": "b", "s3_access_key": "AK", "s3_secret_key": "SK", "s3_prefix": "hps/"})
    s = client.get("/api/settings").json()["backups"]
    client.put("/api/settings/backups", json={**s, "s3_enabled": True, "local_retention_days": 2, "s3_retention_days": 5})
    store: dict[str, bytes] = {}

    class FakeS3:
        def put_object(self, Bucket, Key, Body, **kw):
            store[Key] = Body

        def delete_object(self, Bucket, Key):
            store.pop(Key, None)

    monkeypatch.setattr(svc, "s3_client", lambda conf: FakeS3())
    first = client.post("/api/backups/run").json()
    assert first["status"] == "ok" and first["s3_key"] == f"hps/{first['filename']}" and store
    old = db.get(BackupRun, first["id"])
    old.created_at = datetime.now(timezone.utc) - timedelta(days=3)
    db.commit()
    second = client.post("/api/backups/run").json()
    db.expire_all()
    old = db.get(BackupRun, first["id"])
    assert old.local_path == "" and old.s3_key  # local : 2 j dépassés ; S3 : 5 j non atteints
    assert len(list(bdir.iterdir())) == 1 and len(store) == 2
    old.created_at = datetime.now(timezone.utc) - timedelta(days=6)
    db.commit()
    svc.apply_retention(db, svc.get_setting(db, "backups"), integrations.get(db, "backup"))
    assert list(store) == [second["s3_key"]]


def test_scheduled_once_per_day(client, db, bdir):
    setup(db, client)
    early = datetime(2026, 12, 22, 6, 0, tzinfo=timezone.utc)  # 01:00 à Haïti (< 03:00)
    assert svc.maybe_run_scheduled(db, early) is None
    later = datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc)  # 04:00 à Haïti
    run = svc.maybe_run_scheduled(db, later)
    assert run and run.kind == "auto"
    run.created_at = later
    db.commit()
    assert svc.maybe_run_scheduled(db, later + timedelta(hours=2)) is None


def test_restore_sqlite(client, db, bdir, tmp_path, monkeypatch):
    setup(db, client)
    r = client.post("/api/backups/run").json()
    blob = (bdir / r["filename"]).read_bytes()
    target = tmp_path / "restored.db"
    monkeypatch.setattr(get_settings(), "database_url", f"sqlite:///{target}")
    newer = _archive({"database.sqlite": b""}, revision="zzz999")
    with pytest.raises(svc.BackupError, match="plus récente"):
        svc.restore(newer, PHRASE, {"rev"})
    res = svc.restore(blob, PHRASE, {"rev"})
    assert res["secret_key_matches"]
    import sqlite3
    assert sqlite3.connect(target).execute("select name from plans").fetchall() == [("1 jour",)]


def _archive(files: dict, revision=None) -> bytes:
    import json
    db_name = next(n for n in files if n.startswith("database."))
    man = json.dumps({"format": 1, "database": db_name, "alembic_revision": revision,
                      "files": {n: {"sha256": svc._sha(d), "size": len(d)} for n, d in files.items()}}).encode()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for n, d in {"manifest.json": man, **files}.items():
            info = tarfile.TarInfo(n)
            info.size = len(d)
            tar.addfile(info, io.BytesIO(d))
    return svc.encrypt(buf.getvalue(), PHRASE)


PG = os.environ.get("HPS_TEST_PG_URL")


@pytest.mark.skipif(not PG, reason="HPS_TEST_PG_URL non défini")
def test_postgres_dump_and_restore(monkeypatch, tmp_path):
    """pg_dump -> archive chiffrée -> modification -> pg_restore (base de test JETABLE)."""
    from sqlalchemy import create_engine, text

    from app.db import Base

    eng = create_engine(PG)
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    from sqlalchemy.orm import Session
    with Session(eng) as s:
        s.add(Plan(code="1j", name="avant"))
        s.commit()
    monkeypatch.setattr(get_settings(), "database_url", PG)
    p = tmp_path / "d"
    assert svc.dump_database(p) == "database.dump" and p.stat().st_size > 0
    blob = _archive({"database.dump": p.read_bytes()})
    with eng.begin() as c:
        c.execute(text("update plans set name='apres'"))
    svc.restore(blob, PHRASE, set())
    with eng.connect() as c:
        assert c.execute(text("select name from plans")).scalar() == "avant"
    eng.dispose()
