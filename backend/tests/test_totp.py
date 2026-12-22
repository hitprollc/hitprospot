"""Double authentification TOTP des comptes du tableau de bord."""
import base64
import time
import types

import pytest
from fastapi.testclient import TestClient

from app.api.auth import mfa_limiter
from app.main import app
from app.models import User
from app.services import totp


def test_rfc6238_vector():
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert totp.code_at(secret, 59 // 30) == "287082"
    assert totp.code_at(secret, 1111111109 // 30) == "081804"
    assert totp.match_step(secret, "287 082", now=59) == 1
    assert totp.match_step(secret, "000000", now=59) is None


# Horloge TOTP figée au milieu d'une période de 30 s : sans cela, le test échoue au hasard
# quand il franchit une limite de période (le code « précédent » devient alors valide).
FROZEN = (int(time.time()) // 30) * 30 + 15


@pytest.fixture(autouse=True)
def frozen_totp_clock(monkeypatch):
    monkeypatch.setattr(totp, "time", types.SimpleNamespace(time=lambda: FROZEN))


def now_code(secret, offset=0):
    return totp.code_at(secret, FROZEN // 30 + offset)


def enable(client):
    r = client.post("/api/auth/2fa/setup", json={"password": "secret123"})
    assert r.status_code == 200 and r.json()["uri"].startswith("otpauth://totp/HitProSpot:admin%40test.ht?")
    assert "<svg" in r.json()["qr_svg"]
    secret = r.json()["secret"]
    assert client.post("/api/auth/2fa/enable", json={"code": "000000"}).status_code == 400
    r = client.post("/api/auth/2fa/enable", json={"code": now_code(secret, -1)})
    assert r.status_code == 200 and len(r.json()["recovery_codes"]) == 10
    return secret, r.json()


def test_enable_then_login_requires_code(client, db):
    mfa_limiter.hits.clear()
    old = client.headers["Authorization"]
    secret, res = enable(client)
    # l'ancien jeton est révoqué, le nouveau fonctionne
    assert client.get("/api/auth/me", headers={"Authorization": old}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {res['access_token']}"}).json()["totp_enabled"]
    u = db.get(User, 1)
    db.refresh(u)
    assert u.totp_secret and secret not in u.totp_secret  # chiffré en base

    pub = TestClient(app)
    r = pub.post("/api/auth/login", json={"email": "admin@test.ht", "password": "secret123"}).json()
    assert r["mfa_required"] and not r["access_token"]
    # le jeton intermédiaire n'ouvre pas l'API
    assert pub.get("/api/auth/me", headers={"Authorization": f"Bearer {r['mfa_token']}"}).status_code == 401
    assert pub.post("/api/auth/login/2fa", json={"mfa_token": r["mfa_token"], "code": "123456"}).status_code == 401
    # le code déjà utilisé à l'activation est refusé (rejeu), le suivant passe
    assert pub.post("/api/auth/login/2fa", json={"mfa_token": r["mfa_token"], "code": now_code(secret, -1)}).status_code == 401
    ok = pub.post("/api/auth/login/2fa", json={"mfa_token": r["mfa_token"], "code": now_code(secret)})
    assert ok.status_code == 200 and ok.json()["access_token"]
    # code de secours : usage unique
    rc = res["recovery_codes"][0]
    r = pub.post("/api/auth/login", json={"email": "admin@test.ht", "password": "secret123"}).json()
    assert pub.post("/api/auth/login/2fa", json={"mfa_token": r["mfa_token"], "code": rc}).status_code == 200
    assert pub.post("/api/auth/login/2fa", json={"mfa_token": r["mfa_token"], "code": rc}).status_code == 401
    h = {"Authorization": f"Bearer {ok.json()['access_token']}"}
    assert pub.get("/api/auth/2fa", headers=h).json() == {"enabled": True, "recovery_left": 9}


def test_disable_needs_password_and_code(client, db):
    secret, res = enable(client)
    client.headers["Authorization"] = f"Bearer {res['access_token']}"
    assert client.post("/api/auth/2fa/disable", json={"password": "bad", "code": now_code(secret)}).status_code == 400
    assert client.post("/api/auth/2fa/disable", json={"password": "secret123", "code": res["recovery_codes"][1]}).status_code == 204
    r = TestClient(app).post("/api/auth/login", json={"email": "admin@test.ht", "password": "secret123"}).json()
    assert r["access_token"] and not r["mfa_required"]


def test_admin_resets_other_user_and_cli(client, db):
    from app.cli import main
    from app.models import Role
    from app.security import hash_password

    u = User(email="op@test.ht", password_hash=hash_password("secret123"), role=Role.operator)
    db.add(u)
    db.commit()
    totp.start_setup(u)
    u.totp_enabled = True
    db.commit()
    assert client.post("/api/users/1/reset-2fa").status_code == 400  # pas soi-même
    assert client.post(f"/api/users/{u.id}/reset-2fa").json()["totp_enabled"] is False
    u.totp_enabled = True
    db.commit()
    assert main(["reset-2fa", "OP@test.ht"]) == 0
    db.refresh(u)
    assert not u.totp_enabled and not u.totp_secret
