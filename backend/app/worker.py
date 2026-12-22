"""Worker de synchronisation : `python -m app.worker`."""
import logging
import signal
import time

from .config import get_settings
from .db import SessionLocal
from .services import heartbeat
from .services.backups import maybe_run_scheduled
from .services.notify import check_alerts
from .services.payments import check_pending, reconcile
from .services.sync import sync_all

log = logging.getLogger("hitprospot.worker")
running = True


def _stop(*_):
    global running
    running = False


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    interval = get_settings().sync_interval_seconds
    log.info("worker démarré (intervalle %ss)", interval)
    while running:
        started = time.time()
        db = SessionLocal()
        cycle_ok, cycle_err = True, ""
        try:
            for r in sync_all(db):
                if r.get("error"):
                    log.warning("%s: %s", r["router"], r["error"])
                elif any(r.get(k) for k in ("activated", "expired", "removed", "pushed")):
                    log.info("%s", r)
            paid = check_pending(db)
            if paid:
                log.info("%s paiement(s) confirmé(s) par revérification", paid)
            rec = reconcile(db)
            if rec["recovered"] or rec["errors"]:
                log.warning("réconciliation des paiements : %s", rec)
            try:
                run = maybe_run_scheduled(db)
                if run:
                    log.info("sauvegarde automatique : %s %s", run.status, run.error)
            except Exception:
                db.rollback()
                log.exception("sauvegarde automatique")
            try:
                from .services.webpush import check_expiring

                n = check_expiring(db)
                if n:
                    log.info("%s alerte(s) d'expiration envoyée(s) aux téléphones", n)
            except Exception:
                db.rollback()
                log.exception("alertes push")
            try:
                check_alerts(db)
            except Exception:  # une alerte ne doit jamais bloquer la synchro
                db.rollback()
                log.exception("notifications")
        except Exception as e:
            cycle_ok, cycle_err = False, str(e)
            db.rollback()
            log.exception("cycle de synchronisation")
        finally:
            # surveillance externe : appelée seulement si le cycle s'est bien déroulé
            heartbeat.beat(db, cycle_ok, cycle_err)
            db.close()
        while running and time.time() - started < interval:
            time.sleep(1)


if __name__ == "__main__":
    main()
