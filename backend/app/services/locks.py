"""Verrou par routeur partagé entre l'API et le worker.

La synchronisation d'un routeur et l'application d'un renouvellement sur ce même routeur ne
doivent pas se chevaucher (sinon la synchro pourrait supprimer un code qu'on vient de
renouveler). PostgreSQL : verrou consultatif (pg_advisory_lock) sur une connexion dédiée,
valable entre processus. SQLite (tests, développement) : verrou en mémoire.
"""
from __future__ import annotations

import threading
from collections import defaultdict
from contextlib import contextmanager

from sqlalchemy import text

from ..db import engine

_NAMESPACE = 0x4850  # "HP"
_local_locks: dict[int, threading.RLock] = defaultdict(threading.RLock)


@contextmanager
def router_lock(router_id: int):
    if engine.dialect.name != "postgresql":
        with _local_locks[router_id]:
            yield
        return
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:ns, :id)"), {"ns": _NAMESPACE, "id": router_id})
        conn.commit()
        try:
            yield
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:ns, :id)"), {"ns": _NAMESPACE, "id": router_id})
            conn.commit()
