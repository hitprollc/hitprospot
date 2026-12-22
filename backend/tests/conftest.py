import os
import tempfile

_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False).name
os.environ["HPS_DATABASE_URL"] = f"sqlite:///{_db}"
os.environ["HPS_SECRET_KEY"] = "test-secret-key-test-secret-key-123"
os.environ["HPS_DEMO_MODE"] = "true"
os.environ["HPS_ENV"] = "test"
os.environ["HPS_PUBLIC_URL"] = "http://testserver"
os.environ.pop("HPS_ADMIN_PASSWORD", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import Role, User  # noqa: E402
from app.security import hash_password  # noqa: E402


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture()
def admin(db):
    u = User(email="admin@test.ht", full_name="Admin", password_hash=hash_password("secret123"), role=Role.admin)
    db.add(u)
    db.commit()
    return u


@pytest.fixture()
def client(db, admin):
    from app.main import app

    c = TestClient(app)
    tok = c.post("/api/auth/login", json={"email": "admin@test.ht", "password": "secret123"}).json()["access_token"]
    c.headers["Authorization"] = f"Bearer {tok}"
    return c
