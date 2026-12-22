"""Module 7 : bande passante avancée."""
import json
from decimal import Decimal

import httpx

from app.mikrotik.base import ProfileSpec, split_rate
from app.mikrotik.demo import DemoDriver
from app.mikrotik.routeros import RouterOSDriver
from app.models import Plan, Router, RouterDriver, Voucher, WanLink
from app.services.bandwidth import rate_limit
from app.services.sync import sync_router as _sync
from app.services.vouchers import generate_batch, sync_plan_to_router

PLAN = {"code": "1j", "name": "1 jour", "rate_down": "4M", "rate_up": "1M", "price_htg": "100", "price_usd": "1"}


def test_rate_limit_string():
    p = Plan(code="x", name="x", rate_down="4M", rate_up="1M", priority=8, burst_down="", burst_up="", burst_time=0,
             min_down="", min_up="", fup_rate_down="", fup_rate_up="")
    assert rate_limit(p) == "1M/4M"
    p.priority = 3
    assert rate_limit(p) == "1M/4M 0/0 0/0 0/0 3"
    p.burst_down, p.burst_time = "8M", 10
    assert rate_limit(p) == "1M/4M 1M/8M 750k/3M 10/10 3"
    p.min_down, p.min_up = "1M", "256k"
    assert rate_limit(p) == "1M/4M 1M/8M 750k/3M 10/10 3 256k/1M"
    p.fup_rate_down = "1M"
    assert rate_limit(p, fup=True) == "1M/1M 0/0 0/0 0/0 3"
    assert split_rate("1200/34000") == (1200, 34000) and split_rate("1M/2M") == (1_000_000, 2_000_000)


def test_plan_validation(client):
    bad = [
        {**PLAN, "burst_down": "2M"},  # rafale < débit
        {**PLAN, "min_down": "8M"},  # garanti > débit
        {**PLAN, "fup_bytes": 1000},  # pas de débit réduit
        {**PLAN, "fup_bytes": 1000, "fup_rate_down": "8M"},  # débit réduit > débit
        {**PLAN, "priority": 9},
        {**PLAN, "burst_up": "2 M"},
    ]
    for b in bad:
        assert client.post("/api/plans", json=b).status_code == 422, b
    ok = client.post("/api/plans", json={**PLAN, "priority": 2, "burst_down": "8M", "min_down": "1M",
                                         "fup_bytes": 2_000_000_000, "fup_rate_down": "1M", "fup_rate_up": "512k"})
    assert ok.status_code in (200, 201), ok.text
    assert ok.json()["plan"]["priority"] == 2 and ok.json()["plan"]["fup_rate_up"] == "512k"


def test_parent_queue_and_live(client, db):
    r = Router(name="demo", driver=RouterDriver.demo)
    plan = Plan(code="1j", name="1 jour", rate_down="4M", rate_up="1M", price_htg=Decimal("100"), price_usd=Decimal("1"), priority=4)
    db.add_all([r, plan])
    db.commit()
    db.add(WanLink(router_id=r.id, name="Starlink", interface="ether1", capacity_down_mbps=200, capacity_up_mbps=20))
    db.commit()
    sync_plan_to_router(db, plan, r)
    assert client.get(f"/api/bandwidth/routers/{r.id}").json()["suggested"] == {"down_mbps": 200, "up_mbps": 20}
    assert client.post(f"/api/bandwidth/routers/{r.id}/parent", json={"down_mbps": 0, "up_mbps": 0}).status_code == 400
    res = client.post(f"/api/bandwidth/routers/{r.id}/parent", json={"down_mbps": 200, "up_mbps": 20, "headroom_pct": 90})
    assert res.status_code == 200, res.text
    assert res.json()["config"]["max_limit"] == "18M/180M"
    db.expire_all()
    st = DemoDriver(db, r.id).st
    assert st["queues"]["hps-total"]["target"] == "bridge-hotspot"
    assert st["profiles"]["hps-1j"]["parent_queue"] == "hps-total"
    assert st["profiles"]["hps-1j"]["rate_limit"] == "1M/4M 0/0 0/0 0/0 4"
    # nouveau forfait : rattaché automatiquement à la file parente
    p2 = client.post("/api/plans", json={**PLAN, "code": "1h", "name": "1 h"}).json()["plan"]
    db.expire_all()
    assert DemoDriver(db, r.id).st["profiles"][f"hps-{p2['code']}"]["parent_queue"] == "hps-total"

    # vue temps réel : un client connecté
    admin = db.query(__import__("app.models", fromlist=["User"]).User).first()
    _, vs, _ = generate_batch(db, plan=plan, router=r, quantity=1, created_by=admin)
    db.expire_all()
    drv = DemoDriver(db, r.id)
    assert drv._login(vs[0].code, drv.st["users"][vs[0].code])
    for a in drv.st["active"].values():
        a["rate_down"], a["rate_up"] = 3_000_000, 500_000
    drv._save()
    db.expire_all()
    data = client.get(f"/api/bandwidth/routers/{r.id}/live").json()
    c = data["clients"][0]
    assert c["code"] == vs[0].code and c["plan"] == "1 jour" and c["share_pct"] == 100 and c["parent"] == "hps-total"
    assert data["parent"]["name"] == "hps-total" and data["utilization_pct"] is not None

    # désactivation : profils détachés, file supprimée
    assert client.post(f"/api/bandwidth/routers/{r.id}/parent", json={"enabled": False}).status_code == 200
    db.expire_all()
    st = DemoDriver(db, r.id).st
    assert "hps-total" not in st["queues"] and st["profiles"]["hps-1j"]["parent_queue"] in ("", "none")
    # réglage protégé : non modifiable par l'API générique
    assert client.put("/api/settings/bandwidth", json={"routers": {}}).status_code == 400


def test_fair_use_switches_profile(db, admin):
    r = Router(name="demo", driver=RouterDriver.demo)
    plan = Plan(code="1j", name="1 jour", rate_down="4M", rate_up="1M", price_htg=Decimal("100"), price_usd=Decimal("1"),
                fup_bytes=1_000_000, fup_rate_down="1M", fup_rate_up="256k")
    db.add_all([r, plan])
    db.commit()
    sync_plan_to_router(db, plan, r)
    _, vs, _ = generate_batch(db, plan=plan, router=r, quantity=1, created_by=admin)
    code = vs[0].code
    db.expire_all()
    drv = DemoDriver(db, r.id)
    assert drv.st["profiles"]["hps-1j-fup"]["rate_limit"] == "256k/1M"
    assert drv._login(code, drv.st["users"][code])
    drv.st["users"][code]["bytes_out"] = 1_500_000
    drv._save()
    db.expire_all()
    rep = _sync(db, db.get(Router, r.id))
    assert rep["fup"] == 1
    db.expire_all()
    st = DemoDriver(db, r.id).st
    assert st["users"][code]["profile"] == "hps-1j-fup"
    assert not [a for a in st["active"].values() if a["user"] == code]  # déconnecté pour appliquer le débit
    assert db.query(Voucher).filter_by(code=code).one().fup_applied
    db.expire_all()
    assert _sync(db, db.get(Router, r.id))["fup"] == 0  # pas d'application répétée


def test_routeros_queue_calls():
    calls = []

    def h(req: httpx.Request):
        calls.append((req.method, req.url.path, json.loads(req.content or b"null")))
        if req.url.path.endswith("/queue/simple") and req.method == "GET":
            return httpx.Response(200, json=[{".id": "*1", "name": "<hotspot-123456>", "target": "10.10.0.5/32", "rate": "120000/3400000",
                                              "max-limit": "1M/4M", "dynamic": "true", "parent": "hps-total"}])
        if req.url.path.endswith("/ip/hotspot"):
            return httpx.Response(200, json=[{".id": "*2", "name": "hps-hotspot", "interface": "bridge-hotspot"}])
        if req.method == "GET":
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={})

    d = RouterOSDriver("10.66.0.2", 443, "u", "p", insecure=True)
    d.client = httpx.Client(transport=httpx.MockTransport(h), auth=("u", "p"))
    q = d.queues()[0]
    assert q["rate_up"] == 120000 and q["rate_down"] == 3400000 and q["dynamic"] and q["parent"] == "hps-total"
    assert d.hotspot_interface("hps-hotspot") == "bridge-hotspot"
    d.ensure_profile(ProfileSpec("hps-1j", "1M/4M 0/0 0/0 0/0 4", 1, 86400, "s", parent_queue="hps-total"))
    put = [c for c in calls if c[0] == "PUT" and c[1].endswith("/profile")][0]
    assert put[2]["parent-queue"] == "hps-total" and put[2]["rate-limit"] == "1M/4M 0/0 0/0 0/0 4"
    d.ensure_profile(ProfileSpec("hps-1h", "1M/2M", 1, 3600, "s"))
    assert "parent-queue" not in [c for c in calls if c[0] == "PUT" and c[1].endswith("/profile")][1][2]
