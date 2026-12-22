"""Modules 5-6 : supervision Starlink / multi-WAN."""
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app.mikrotik.demo import DemoDriver
from app.mikrotik.routeros import parse_ping
from app.models import Router, RouterDriver, WanLink, WanOutage, WanSample, utcnow
from app.services import wan


def env(db, client):
    r = Router(name="demo", driver=RouterDriver.demo)
    db.add(r)
    db.commit()
    a = client.post("/api/wan/links", json={"router_id": r.id, "name": "Starlink 1", "interface": "ether1",
                                            "gateway": "100.64.0.1", "capacity_down_mbps": 200, "capacity_up_mbps": 20})
    b = client.post("/api/wan/links", json={"router_id": r.id, "name": "Starlink 2", "interface": "ether2",
                                            "gateway": "192.168.1.1", "priority": 2, "ping_target": "8.8.8.8"})
    assert a.status_code == 201 and b.status_code == 201, a.text + b.text
    return r, db.get(WanLink, a.json()["id"]), db.get(WanLink, b.json()["id"])


def test_collect_rates_outage_and_availability(client, db):
    r, l1, l2 = env(db, client)
    drv = DemoDriver(db, r.id)
    t0 = utcnow()
    wan.collect(db, r, drv, t0)  # référence des compteurs
    drv.st["ifaces"]["ether1"]["rx"] += 150_000_000  # 150 Mo en 60 s => 20 Mb/s
    wan.collect(db, r, drv, t0 + timedelta(seconds=60))
    db.refresh(l1)
    assert 19_000_000 <= l1.rx_bps <= 21_000_000 and l1.online and l1.latency_ms is not None
    drv.st["ifaces"]["ether1"]["running"] = False  # coupure Starlink 1
    wan.collect(db, r, drv, t0 + timedelta(seconds=120))
    assert db.execute(select(WanOutage).where(WanOutage.link_id == l1.id, WanOutage.ended_at.is_(None))).scalar_one()
    drv.st["ifaces"]["ether1"]["running"] = True
    wan.collect(db, r, drv, t0 + timedelta(seconds=180))
    o = db.execute(select(WanOutage).where(WanOutage.link_id == l1.id)).scalar_one()
    assert o.ended_at is not None and o.reason == "interface coupée"
    av = wan.availability(db, l1.id, t0 - timedelta(hours=1))
    assert av == pytest.approx(66.67, abs=0.1)
    assert db.execute(select(WanSample).where(WanSample.link_id == l2.id)).scalars().all()


def test_saturation_flag_feeds_notifications(client, db):
    r, l1, _ = env(db, client)
    drv = DemoDriver(db, r.id)
    t0 = utcnow()
    wan.collect(db, r, drv, t0)
    drv.st["ifaces"]["ether1"]["rx"] += int(195e6 / 8 * 60)  # 195 Mb/s sur 200
    assert wan.collect(db, r, drv, t0 + timedelta(seconds=60)) == ["Starlink 1"]
    assert db.get(Router, r.id).stats["wan_saturated"] == ["Starlink 1"]


def test_counter_reset_after_reboot(client, db):
    r, l1, _ = env(db, client)
    drv = DemoDriver(db, r.id)
    t0 = utcnow()
    drv.st["ifaces"]["ether1"]["rx"] = 10_000_000_000
    wan.collect(db, r, drv, t0)
    drv.st["ifaces"]["ether1"]["rx"] = 1_000  # redémarrage : compteurs remis à zéro
    wan.collect(db, r, drv, t0 + timedelta(seconds=60))
    s = db.execute(select(WanSample).where(WanSample.link_id == l1.id)).scalar_one()
    assert 0 <= s.rx_bytes < 10_000_000  # pas de valeur négative ni absurde


def test_speedtest_skipped_when_link_busy(client, db):
    r, l1, _ = env(db, client)
    l1.rx_bps = 150_000_000  # 75 % de 200 Mb/s
    db.commit()
    res = client.post(f"/api/wan/routers/{r.id}/speedtest?link_id={l1.id}").json()
    assert res["status"] == "skipped"
    l1.rx_bps = 5_000_000
    db.commit()
    res = client.post(f"/api/wan/routers/{r.id}/speedtest?link_id={l1.id}").json()
    assert res["status"] == "ok" and res["down_mbps"] > 10


def test_multiwan_script(client, db):
    r, l1, l2 = env(db, client)
    s = client.post(f"/api/wan/routers/{r.id}/script", json={"mode": "balance"}).json()["script"]
    assert f"routing table add name=hps-wan{l1.id} fib" in s
    assert "dst-address=1.1.1.1/32 gateway=100.64.0.1 scope=10" in s
    assert "check-gateway=ping distance=1" in s and "per-connection-classifier=both-addresses-and-ports:2/0" in s
    assert "add-default-route=no" in s and "Safe Mode" in s
    f = client.post(f"/api/wan/routers/{r.id}/script", json={"mode": "failover"}).json()["script"]
    assert "per-connection-classifier" not in f
    # même cible de ping pour deux liens : refusé (la détection serait faussée)
    client.put(f"/api/wan/links/{l2.id}", json={"router_id": r.id, "name": "Starlink 2", "interface": "ether2",
                                                "gateway": "192.168.1.1", "ping_target": "1.1.1.1"})
    assert client.post(f"/api/wan/routers/{r.id}/script", json={"mode": "failover"}).status_code == 400
    # injection impossible dans les champs
    assert client.post("/api/wan/links", json={"router_id": r.id, "name": "x", "interface": "ether3; /system reset",
                                               "gateway": "1.2.3.4"}).status_code == 422


def test_detect_and_overview(client, db):
    r, l1, _ = env(db, client)
    found = client.post(f"/api/wan/routers/{r.id}/detect").json()
    assert {f["interface"] for f in found} == {"ether1", "ether2"} and all(f["known"] for f in found)
    ov = client.get(f"/api/wan?router_id={r.id}").json()
    assert len(ov["links"]) == 2 and "availability" in ov["links"][0]


def test_parse_ping_and_routeros_requests():
    assert parse_ping([{"seq": "0", "time": "31ms"}, {"sent": "3", "received": "2", "packet-loss": "33", "avg-rtt": "28ms512us"}], 3) == \
        {"sent": 3, "received": 2, "loss_pct": 33, "avg_ms": 28.51}
    assert parse_ping([{"sent": "3", "received": "0", "packet-loss": "100"}], 3)["avg_ms"] is None
    from app.mikrotik.routeros import RouterOSDriver

    calls = []

    def h(req: httpx.Request):
        import json as _j
        calls.append((req.url.path, _j.loads(req.content or b"null")))
        return httpx.Response(200, json=[{"sent": "3", "received": "3", "packet-loss": "0", "avg-rtt": "40ms"}])

    d = RouterOSDriver("10.66.0.2", 443, "u", "p", insecure=True)
    d.client = httpx.Client(transport=httpx.MockTransport(h), auth=("u", "p"))
    assert d.ping("1.1.1.1", 3, "hps-wan1")["avg_ms"] == 40
    assert calls[0] == ("/rest/ping", {"address": "1.1.1.1", "count": "3", "interval": "200ms", "routing-table": "hps-wan1"})
