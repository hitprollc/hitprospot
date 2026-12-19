from datetime import datetime, timezone

from app.mikrotik.base import format_ros_duration, parse_ros_duration
from app.mikrotik.scripts import on_login_script, provisioning_script
from app.services.sync import parse_comment, parse_router_datetime


def test_durations():
    assert parse_ros_duration("1w2d3h4m5s") == 7 * 86400 + 2 * 86400 + 3 * 3600 + 4 * 60 + 5
    assert parse_ros_duration("1d02:03:04") == 86400 + 2 * 3600 + 3 * 60 + 4
    assert parse_ros_duration("00:10:00") == 600
    assert parse_ros_duration("") == 0
    assert format_ros_duration(86400) == "1d00:00:00"
    assert format_ros_duration(3600) == "01:00:00"
    assert parse_ros_duration(format_ros_duration(3 * 86400 + 125)) == 3 * 86400 + 125


def test_router_dates():
    tz = "America/Port-au-Prince"
    d = parse_router_datetime("2026-12-20 10:00:00", tz)
    assert d == datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)  # UTC-5 en décembre
    assert parse_router_datetime("dec/20/2026 10:00:00", tz) == d
    assert parse_router_datetime("garbage", tz) is None
    today = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
    t = parse_router_datetime("23:00:00", "UTC", today=today)
    assert t == datetime(2026, 12, 20, 23, 0, tzinfo=timezone.utc)


def test_comment():
    m = parse_comment("hps|v=12|b=3|first=2026-12-19 10:00:00|exp=2026-12-20 10:00:00")
    assert m["v"] == "12" and m["exp"] == "2026-12-20 10:00:00"


def test_on_login_script():
    s = on_login_script(86400)
    assert "interval=1d00:00:00" in s
    assert 'hps-exp-' in s and "/ip hotspot user remove" in s and "|exp=" in s
    assert s.count("{") == s.count("}")
    s0 = on_login_script(0)
    assert "scheduler" not in s0 and "|first=" in s0


def test_provisioning_script():
    s = provisioning_script(router_name="R1", router_wg_private_key="PRIV", router_wg_ip="10.66.0.2", wg_prefix=24,
                            server_public_key="PUB", server_endpoint="1.2.3.4", server_port=51820, server_wg_ip="10.66.0.1",
                            wg_network="10.66.0.0/24", api_username="hitprospot", api_password="pw", timezone="America/Port-au-Prince")
    assert "endpoint-address=1.2.3.4" in s and "address=10.66.0.1/32" in s and "rest-api" in s
    assert "www-ssl" in s and "address=10.66.0.0/24" in s
