import json

import httpx

from app.mikrotik.base import HotspotUserSpec, ProfileSpec
from app.mikrotik.routeros import RouterOSDriver


def make(handler):
    d = RouterOSDriver("10.66.0.2", 443, "u", "p", insecure=True)
    d.client = httpx.Client(transport=httpx.MockTransport(handler), auth=("u", "p"))
    return d


def test_add_user_and_profile():
    calls = []

    def h(req: httpx.Request):
        calls.append((req.method, req.url.path, json.loads(req.content or b"null"), dict(req.url.params)))
        if req.method == "GET":
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={".id": "*1"})

    d = make(h)
    d.ensure_profile(ProfileSpec("hps-1j", "1M/3M", 2, 86400, "script"))
    d.add_user(HotspotUserSpec("123456", "123456", "hps-1j", "hps|v=1", limit_uptime_seconds=3600, limit_bytes_total=1000))
    assert calls[0][:2] == ("GET", "/rest/ip/hotspot/user/profile") and calls[0][3] == {"name": "hps-1j"}
    assert calls[1][0] == "PUT" and calls[1][2]["rate-limit"] == "1M/3M" and calls[1][2]["shared-users"] == "2"
    body = calls[2][2]
    assert calls[2][:2] == ("PUT", "/rest/ip/hotspot/user")
    assert body["limit-uptime"] == "01:00:00" and body["limit-bytes-total"] == "1000" and body["profile"] == "hps-1j"


def test_list_and_errors():
    def h(req: httpx.Request):
        if req.url.path.endswith("/ip/hotspot/active"):
            return httpx.Response(200, json=[{".id": "*A", "user": "111", "address": "10.10.0.5", "mac-address": "AA:BB", "uptime": "1h2m3s", "bytes-in": "10", "bytes-out": "20"}])
        if req.url.path.endswith("/ip/hotspot/user"):
            return httpx.Response(400, json={"error": 400, "message": "Bad Request", "detail": "failure: already have user"})
        return httpx.Response(404)

    d = make(h)
    a = d.list_active()[0]
    assert a.uptime_seconds == 3723 and a.bytes_out == 20 and a.mac == "AA:BB"
    res = d.add_users([HotspotUserSpec("1", "1", "p", "c")])
    assert res[0][1] and "already have" in res[0][1]


def test_scripts_and_unbind_mac():
    calls = []
    store = {"/rest/system/script": [{".id": "*S", "name": "hps-start", "source": "OLD", "policy": "read"}],
             "/rest/ip/hotspot/user": [{".id": "*U", "name": "123", "comment": "hps|v=1|mac=AA:BB:CC:DD:EE:FF|first=x"}]}

    def h(req: httpx.Request):
        calls.append((req.method, req.url.path, json.loads(req.content or b"null")))
        if req.method == "GET":
            rows = store.get(req.url.path, [])
            name = req.url.params.get("name")
            return httpx.Response(200, json=[r for r in rows if not name or r.get("name") == name])
        return httpx.Response(200, json={})

    d = make(h)
    assert d.ensure_script("hps-start", "NEW", "read,write,policy,test") is True
    assert calls[-1][:2] == ("PATCH", "/rest/system/script/*S") and calls[-1][2]["source"] == "NEW"
    assert d.ensure_script("hps-expire", "X", "read") is True and calls[-1][0] == "PUT"
    store["/rest/system/script"][0].update(source="NEW", policy="read,write,policy,test")
    n = len(calls)
    assert d.ensure_script("hps-start", "NEW", "read,write,policy,test") is False and len(calls) == n + 1
    d.unbind_mac("123")
    patch = [c for c in calls if c[0] == "PATCH" and c[1] == "/rest/ip/hotspot/user/*U"][0][2]
    assert patch["mac-address"] == "00:00:00:00:00:00" and "|mac=" not in patch["comment"]


def test_renew_user_executes_script_and_validates_names():
    import pytest

    from app.mikrotik.base import RouterError

    calls = []

    def h(req: httpx.Request):
        calls.append((req.method, req.url.path, json.loads(req.content or b"null")))
        if req.url.path == "/rest/execute":
            return httpx.Response(200, json={"ret": "extended=1900000000"})
        return httpx.Response(200, json=[])

    d = make(h)
    assert d.renew_user("123456", 86400, "hps-1j", 0, 0, 3600) == "extended=1900000000"
    script = calls[0][2]["script"]
    assert calls[0][:2] == ("POST", "/rest/execute") and 'u="123456" v=86400 ov=3600 p="hps-1j"' in script
    with pytest.raises(RouterError):
        d.renew_user('1"; /system reset', 60, "hps-1j", 0, 0, 0)  # injection impossible
