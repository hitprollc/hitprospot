"""Callbacks de paiement simultanés sur PostgreSQL (verrou de ligne réel).

Exécuté seulement si HPS_TEST_PG_URL pointe vers une base PostgreSQL de test JETABLE
(toutes les tables y sont recréées), par exemple :
  HPS_TEST_PG_URL=postgresql+psycopg://hitprospot:hitprospot@localhost/hps_test python -m pytest tests/test_pg_concurrency.py
"""
import os
import threading
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

URL = os.environ.get("HPS_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not URL, reason="HPS_TEST_PG_URL non défini")


def test_parallel_callbacks_postgres(monkeypatch):
    from app import db as dbmod
    from app.db import Base
    from app.models import Payment, Plan, Router, RouterDriver, Sale, Voucher
    from app.payments.base import VerifyResult
    from app.services import payments as paysvc

    engine = create_engine(URL, pool_size=20)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    Session = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(dbmod, "SessionLocal", Session)
    s = Session()
    plan = Plan(code="1h", name="1h", validity_seconds=3600, price_htg=Decimal("50"))
    router = Router(name="demo", driver=RouterDriver.demo)
    s.add_all([plan, router])
    s.commit()
    pay = paysvc.create_payment(s, "moncash", plan, router, "HTG")
    barrier = threading.Barrier(8)
    errors = []

    def worker():
        sess = Session()
        try:
            p = sess.get(Payment, pay.id)
            barrier.wait()
            paysvc.fulfill(sess, p, VerifyResult(paid=True, provider_reference="TX-PAR"))
        except Exception as e:  # pragma: no cover
            errors.append(e)
        finally:
            sess.close()

    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert s.execute(select(func.count()).select_from(Voucher)).scalar() == 1
    assert s.execute(select(func.count()).select_from(Sale)).scalar() == 1
    s.close()
    Base.metadata.drop_all(engine)
