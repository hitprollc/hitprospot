"""Module 3 : tickets QR (PDF A4, rouleau thermique 58 / 80 mm, logo)."""
import base64
import io
from decimal import Decimal

from PIL import Image

from app.models import Plan, Router, RouterDriver
from app.services.vouchers import generate_batch, sync_plan_to_router


def env(db, admin, n=10, same_password=True):
    p = Plan(code="1j", name="1 jour", validity_seconds=86400, price_htg=Decimal("75"), price_usd=Decimal("0.6"))
    r = Router(name="demo", driver=RouterDriver.demo, hotspot_dns_name="wifi.test")
    db.add_all([p, r])
    db.commit()
    sync_plan_to_router(db, p, r)
    batch, vs, _ = generate_batch(db, plan=p, router=r, quantity=n, created_by=admin, same_password=same_password)
    return batch, vs


def png(w=120, h=40) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (79, 70, 229)).save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def test_pdf_formats(client, db, admin):
    batch, vs = env(db, admin, n=30, same_password=False)
    client.put("/api/tickets/logo", json={"data_url": png()})
    for fmt in ("a4", "58", "80"):
        r = client.get(f"/api/tickets/pdf?batch_id={batch.id}&fmt={fmt}")
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf", r.text
        pdf = r.content
        assert pdf.startswith(b"%PDF")
        pages = pdf.count(b"/Type /Page\n") or pdf.count(b"/Type /Page ")
        if fmt != "a4":
            assert b"/MediaBox [ 0 0 %s" % (b"164.4094" if fmt == "58" else b"226.7717") in pdf or pages >= 30
    one = client.get(f"/api/tickets/pdf?ids={vs[0].id}&fmt=80")
    assert one.status_code == 200


def test_qr_contains_login_url(db, admin):
    from app.services import tickets

    calls = []
    orig = tickets._qr
    tickets._qr = lambda c, data, *a: calls.append(data)
    try:
        batch, vs = env(db, admin, n=2)
        tickets.build_pdf(db, vs, "58", "HTG", "ht")
    finally:
        tickets._qr = orig
    assert calls[0] == f"http://wifi.test/login?username={vs[0].code}&password={vs[0].password}"


def test_logo_validation(client, db, admin):
    assert client.put("/api/tickets/logo", json={"data_url": "data:image/svg+xml;base64,PHN2Zz4="}).status_code == 400
    assert client.put("/api/tickets/logo", json={"data_url": "data:image/png;base64,AAAA"}).status_code == 400
    assert client.put("/api/tickets/logo", json={"data_url": png()}).status_code == 204
    r = client.get("/api/tickets/logo")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert client.delete("/api/tickets/logo").status_code == 204
    assert client.get("/api/tickets/logo").status_code == 404


def test_reseller_cannot_print_other_codes(client, db, admin):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.models import Role, User
    from app.security import hash_password

    batch, vs = env(db, admin, n=2)
    rid = client.post("/api/resellers", json={"name": "R"}).json()["id"]
    db.add(User(email="r@test.ht", full_name="R", password_hash=hash_password("secret123"), role=Role.reseller, reseller_id=rid))
    db.commit()
    rc = TestClient(app)
    rc.headers["Authorization"] = "Bearer " + rc.post("/api/auth/login", json={"email": "r@test.ht", "password": "secret123"}).json()["access_token"]
    assert rc.get(f"/api/tickets/pdf?batch_id={batch.id}").status_code == 404
    assert rc.put("/api/tickets/logo", json={"data_url": png()}).status_code == 403
