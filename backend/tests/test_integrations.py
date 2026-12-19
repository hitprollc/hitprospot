from app.models import Setting
from app.services import integrations


def test_dashboard_overrides_env_and_secrets_encrypted(client, db):
    r = client.put("/api/integrations/moncash", json={"mode": "live", "client_id": "cid-123", "client_secret": "super-secret-value"})
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["client_id"]["value"] == "cid-123" and view["client_id"]["source"] == "dashboard"
    assert view["client_secret"]["is_set"] and "value" not in view["client_secret"]
    assert view["client_secret"]["hint"] == "••••alue"
    raw = db.get(Setting, "integrations").value["moncash"]["client_secret"]
    db.expire_all()
    assert raw != "super-secret-value"  # chiffré en base
    cfg = integrations.get(db, "moncash")
    assert cfg == {"mode": "live", "client_id": "cid-123", "client_secret": "super-secret-value"}
    # aucun secret dans la lecture complète
    assert "super-secret-value" not in client.get("/api/integrations").text
    # absent / None = inchangé ; "" = retour à .env
    client.put("/api/integrations/moncash", json={"client_id": "cid-456"})
    assert integrations.get(db, "moncash")["client_secret"] == "super-secret-value"
    client.put("/api/integrations/moncash", json={"client_secret": ""})
    db.expire_all()
    assert integrations.get(db, "moncash")["client_secret"] == ""


def test_validation_and_effect(client, db):
    assert client.put("/api/integrations/moncash", json={"mode": "prod"}).status_code == 422
    assert client.put("/api/integrations/general", json={"public_url": "ftp://x"}).status_code == 422
    assert client.put("/api/integrations/wireguard", json={"port": "70000"}).status_code == 422
    assert client.put("/api/integrations/unknown", json={}).status_code == 404
    client.put("/api/integrations/general", json={"public_url": "https://wifi.example.ht/"})
    assert client.get("/api/settings").json()["system"]["public_url"] == "https://wifi.example.ht"
    # provisionnement WireGuard à partir des valeurs du tableau de bord
    rid = client.post("/api/routers", json={"name": "r1"}).json()["id"]
    assert client.get(f"/api/routers/{rid}/provisioning.rsc").status_code == 400
    client.put("/api/integrations/wireguard", json={"endpoint": "203.0.113.5", "port": 51821, "server_public_key": "PUBKEY="})
    rsc = client.get(f"/api/routers/{rid}/provisioning.rsc").text
    assert "endpoint-address=203.0.113.5 endpoint-port=51821" in rsc and 'public-key="PUBKEY="' in rsc
    # NatCash configuré depuis le tableau de bord
    assert client.get("/api/settings").json()["system"]["providers"]["natcash"] is False
    client.put("/api/integrations/natcash", json={"api_url": "https://api.natcash.example", "api_key": "k" * 10, "secret": "s" * 10})
    assert client.get("/api/settings").json()["system"]["providers"]["natcash"] is True
    t = client.post("/api/integrations/moncash/test").json()
    assert t["ok"] is False


def test_admin_only(client, db):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.models import Role, User
    from app.security import hash_password
    db.add(User(email="op@test.ht", password_hash=hash_password("secret123"), role=Role.operator))
    db.commit()
    c = TestClient(app)
    tok = c.post("/api/auth/login", json={"email": "op@test.ht", "password": "secret123"}).json()["access_token"]
    c.headers["Authorization"] = f"Bearer {tok}"
    assert c.get("/api/integrations").status_code == 403
    assert c.put("/api/integrations/moncash", json={"client_id": "x"}).status_code == 403
