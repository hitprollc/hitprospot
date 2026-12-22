"""Module 9 : mode local sans VPS (mini-PC sur le réseau du MikroTik)."""
import pytest

from app.config import get_settings
from app.mikrotik.security import security_script
from app.models import Router
from app.services import integrations
from app.services.wireguard import render_peers


@pytest.fixture()
def local(monkeypatch, db):
    s = get_settings()
    monkeypatch.setattr(s, "deploy_mode", "local")
    monkeypatch.setattr(s, "local_server_ip", "")
    integrations.update(db, "general", {"public_url": "http://192.168.88.10"})
    return s


def test_cloud_default_uses_wireguard(client, db):
    r = client.post("/api/routers", json={"name": "VPS", "host": ""}).json()
    assert r["access"] == "wireguard" and r["wg_ip"] and r["host"] == r["wg_ip"]
    assert client.get("/api/settings").json()["system"]["deploy_mode"] == "cloud"


def test_local_router_without_wireguard(client, db, local):
    assert client.get("/api/settings").json()["system"] == {**client.get("/api/settings").json()["system"],
                                                          "deploy_mode": "local", "local_server_ip": "192.168.88.10"}
    assert client.post("/api/routers", json={"name": "A", "host": ""}).status_code == 422  # IP requise
    assert client.post("/api/routers", json={"name": "A", "host": "8.8.8.8"}).status_code == 422  # IP publique refusée
    r = client.post("/api/routers", json={"name": "hAP", "host": "192.168.88.1"})
    assert r.status_code == 201, r.text
    r = r.json()
    assert r["access"] == "lan" and r["wg_ip"] is None and r["wg_public_key"] == "" and r["host"] == "192.168.88.1"
    script = client.get(f"/api/routers/{r['id']}/provisioning.rsc").text
    assert "/interface wireguard" not in script and "address=192.168.88.10/32" in script
    assert "src-address=192.168.88.10" in script and "www-ssl" in script
    hs = client.post(f"/api/routers/{r['id']}/hotspot.rsc", json={}).text
    assert "walled-garden ip add dst-address=192.168.88.10" in hs
    sec = client.post(f"/api/routers/{r['id']}/security-script", json={"lan_interface": "ether2"}).text
    lines = sec.splitlines()
    accept = next(i for i, x in enumerate(lines) if "portail local" in x and x.startswith("/ip"))
    drop = next(i for i, x in enumerate(lines) if "clients vers reseaux prives" in x)
    assert accept > drop  # ajoutée après le blocage => placée au-dessus (place-before=0)
    assert render_peers(db).count("[Peer]") == 0


def test_switch_router_to_wireguard_generates_keys(client, db, local):
    r = client.post("/api/routers", json={"name": "hAP", "host": "192.168.88.1"}).json()
    body = {"name": "hAP", "host": "", "access": "wireguard"}
    u = client.put(f"/api/routers/{r['id']}", json=body).json()
    assert u["access"] == "wireguard" and u["wg_ip"] and u["host"] == u["wg_ip"]
    assert "[Peer]" in render_peers(db)


def test_local_ip_must_be_known(client, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "deploy_mode", "local")
    integrations.update(db, "general", {"public_url": "https://wifi.exemple.ht"})
    r = client.post("/api/routers", json={"name": "hAP", "host": "10.0.0.1"}).json()
    assert client.get(f"/api/routers/{r['id']}/provisioning.rsc").status_code == 400
    monkeypatch.setattr(get_settings(), "local_server_ip", "10.0.0.5")
    assert "address=10.0.0.5/32" in client.get(f"/api/routers/{r['id']}/provisioning.rsc").text


def test_security_script_without_portal_ip_unchanged():
    assert "portail local" not in security_script(lan_interface="ether2")
