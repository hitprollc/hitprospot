"""Codes utilisables sur tous les sites (itinérance).

Un code est créé sur un routeur (site A). Quand le client le saisit sur un autre site (B), le VPS
le TRANSFÈRE : il est retiré de A puis créé sur B avec ce qui reste (même échéance, données et
temps restants). Il n'existe ainsi que sur un seul routeur à la fois et l'expiration reste
appliquée par le routeur, même si le VPS tombe ensuite.

- Code en cours : créé sur B avec la même échéance (|xts=) ; le script hps-guard du routeur le
  désactive à l'heure prévue.
- Code pas encore utilisé : créé neuf sur B (avec les durées de renouvellement mises de côté).
- Si A est injoignable au moment du transfert, le transfert a lieu quand même (le client est sur B)
  et A est nettoyé à sa prochaine synchronisation (stale_router_id).
Le transfert exige le VPS joignable depuis B (walled garden) ; sans VPS, le code ne marche que sur
le site où il se trouve.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..mikrotik.base import HotspotUserSpec, RouterError
from ..mikrotik.factory import get_driver
from ..models import Plan, Renewal, Router, Voucher, VoucherStatus, utcnow
from .locks import router_lock
from .settings_store import get_setting
from .sync import parse_comment
from .vouchers import ensure_profiles, ensure_router_scripts, user_spec

log = logging.getLogger("hitprospot.roaming")
MIN_LEFT = timedelta(seconds=60)  # pas de transfert pour moins d'une minute restante

MESSAGES = {
    "disabled": ("Ce code n'est valable que sur son site.", "Kòd sa a mache sèlman sou sit kote li te achte a.",
                 "This code only works at the site where it was bought."),
    "expired": ("Ce code est expiré ou épuisé.", "Kòd sa a ekspire oswa li fini.", "This code has expired or is used up."),
    "pending": ("Un renouvellement est en cours : réessayez dans quelques minutes.",
                "Gen yon renouvèlman k ap fèt : eseye ankò nan kèk minit.",
                "A renewal is being applied: try again in a few minutes."),
    "conflict": ("Ce code existe déjà sur ce site.", "Kòd sa a deja egziste sou sit sa a.", "This code already exists at this site."),
    "router": ("Le routeur de ce site ne répond pas : réessayez.", "Routè sit sa a pa reponn : eseye ankò.",
               "This site's router is not responding: try again."),
    "ambiguous": ("Plusieurs codes correspondent : contactez le support.", "Plizyè kòd sanble : kontakte sipò a.",
                  "Several codes match: contact support."),
}
LANGS = ("fr", "ht", "en")


def message(key: str, lang: str = "fr") -> str:
    return MESSAGES[key][LANGS.index(lang) if lang in LANGS else 0]


class RoamError(Exception):
    def __init__(self, key: str):
        super().__init__(MESSAGES[key][0])
        self.key = key


@dataclass
class Found:
    voucher: Voucher | None
    local: bool  # déjà sur le routeur demandé


def enabled(db: Session) -> bool:
    return bool(get_setting(db, "roaming").get("enabled"))


def clean(code: str) -> str:
    return re.sub(r"\s+", "", code or "")


def find(db: Session, router_id: int, code: str, password: str) -> Found:
    """Cherche le code sur le routeur demandé, sinon (itinérance active) sur les autres sites."""
    code = clean(code)
    v = db.execute(select(Voucher).where(Voucher.router_id == router_id, Voucher.code == code)).scalar_one_or_none()
    if v:
        return Found(v, True)
    if not enabled(db):
        return Found(None, False)
    pw = clean(password) or code
    rows = [x for x in db.execute(select(Voucher).where(Voucher.code == code, Voucher.status.in_(
        [VoucherStatus.new, VoucherStatus.active]))).scalars() if x.password == pw]
    if len(rows) > 1:
        raise RoamError("ambiguous")
    return Found(rows[0] if rows else None, False)


def _remaining(v: Voucher, plan: Plan, live_bytes: int, live_uptime: int) -> tuple[int, int, int, int]:
    used_b = int(v.carried_bytes or 0) + live_bytes
    used_u = int(v.carried_uptime or 0) + live_uptime
    left_b = plan.data_limit_bytes - used_b if plan.data_limit_bytes else 0
    left_u = plan.uptime_limit_seconds - used_u if plan.uptime_limit_seconds else 0
    if (plan.data_limit_bytes and left_b <= 0) or (plan.uptime_limit_seconds and left_u <= 0):
        raise RoamError("expired")
    return used_b, used_u, left_b, left_u


def _added_seconds(db: Session, v: Voucher) -> int:
    """Durées mises de côté par des renouvellements d'un code pas encore utilisé (|add= sur le routeur)."""
    total = 0
    for ren in db.execute(select(Renewal).where(Renewal.voucher_id == v.id, Renewal.status == "applied")
                          .order_by(Renewal.id)).scalars():
        if ren.mode in ("reset", "repushed", "extended"):
            total = 0
        elif ren.mode == "added" and ren.previous_plan_id:
            old = db.get(Plan, ren.previous_plan_id)
            total += old.validity_seconds if old else 0
    return total


def transfer(db: Session, v: Voucher, target: Router) -> Voucher:
    """Transfère le code vers `target` (commit inclus). Lève RoamError."""
    if not enabled(db):
        raise RoamError("disabled")
    if v.router_id == target.id:
        return v
    now = utcnow()
    plan = db.get(Plan, v.plan_id)
    if v.status not in (VoucherStatus.new, VoucherStatus.active) or not v.pushed or not plan:
        raise RoamError("expired")
    exp = v.expires_at if v.expires_at is None or v.expires_at.tzinfo else v.expires_at.replace(tzinfo=now.tzinfo)
    if exp and exp - now < MIN_LEFT:
        raise RoamError("expired")
    if db.execute(select(Renewal.id).where(Renewal.voucher_id == v.id, Renewal.status == "pending")).first():
        raise RoamError("pending")
    if db.execute(select(Voucher.id).where(Voucher.router_id == target.id, Voucher.code == v.code)).first():
        raise RoamError("conflict")
    if not target.is_enabled:
        raise RoamError("router")
    source = db.get(Router, v.router_id)
    db.commit()

    # 1. Site d'origine : état réel du code puis désactivation (il ne doit pas servir sur 2 sites)
    live = None
    source_done = False
    with router_lock(source.id):
        try:
            drv = get_driver(db, source)
            try:
                live = drv.get_user(v.code)
                if live:
                    meta = parse_comment(live.comment)
                    if "expired" in meta or live.disabled:
                        raise RoamError("expired")
                    if "pend" in meta:
                        raise RoamError("pending")  # horloge du routeur pas encore à l'heure
                    drv.set_user_disabled(v.code, True)
                source_done = True
            finally:
                drv.close()
        except RouterError as e:
            log.warning("transfert %s : site d'origine %s injoignable (%s), nettoyage différé", v.code, source.name, e)

    meta = parse_comment(live.comment) if live else {}
    xts = None
    if meta.get("xts", "").isdigit():
        xts = int(meta["xts"])
    elif exp:
        xts = int(exp.timestamp())
    if xts is not None and xts - now.timestamp() < MIN_LEFT.total_seconds():
        _restore(db, source, v, source_done and live is not None)
        raise RoamError("expired")
    started = xts is not None or bool(v.first_login_at) or "first" in meta
    try:
        used_b, used_u, left_b, left_u = _remaining(v, plan, (live.bytes_in + live.bytes_out) if live else 0,
                                                     live.uptime_seconds if live else 0)
    except RoamError:
        _restore(db, source, v, source_done and live is not None)
        raise

    base = user_spec(v, plan, target)
    comment = base.comment
    if started and xts is not None:
        first = (v.first_login_at or now).astimezone(now.tzinfo).strftime("%Y-%m-%d %H:%M:%S")
        comment += f"|tz=UTC|first={first}|xts={xts}"
    elif not started:
        add = int(meta["add"]) if meta.get("add", "").isdigit() else _added_seconds(db, v)
        if add:
            comment += f"|add={add}"
    spec = HotspotUserSpec(name=v.code, password=v.password, profile=plan.profile_name, comment=comment,
                           server="all", limit_uptime_seconds=max(0, left_u), limit_bytes_total=max(0, left_b))

    # 2. Site d'arrivée : création du code avec ce qui reste
    with router_lock(target.id):
        try:
            drv = get_driver(db, target)
            try:
                ensure_router_scripts(drv)
                ensure_profiles(db, drv, target, plan)
                if drv.get_user(v.code):
                    drv.remove_user(v.code)  # reste d'un ancien passage sur ce site
                drv.add_user(spec)
            finally:
                drv.close()
        except RouterError as e:
            log.warning("transfert %s vers %s impossible : %s", v.code, target.name, e)
            _restore(db, source, v, source_done and live is not None)
            raise RoamError("router") from e

    # 3. Ancien routeur : suppression (ou plus tard s'il est injoignable)
    stale = not source_done
    if source_done and live is not None:
        try:
            with router_lock(source.id):
                drv = get_driver(db, source)
                try:
                    drv.remove_user(v.code)
                finally:
                    drv.close()
        except RouterError:
            stale = True  # désactivé là-bas : sera supprimé à la prochaine synchro

    v.router_id = target.id
    v.carried_bytes, v.carried_uptime = used_b, used_u
    v.bytes_in = v.bytes_out = v.uptime_seconds = 0
    v.stale_router_id = source.id if stale else None
    v.roamed_at = now
    v.pushed, v.push_error = True, ""
    if started and xts is not None:
        from datetime import datetime, timezone

        v.expires_at = datetime.fromtimestamp(xts, tz=timezone.utc)
        if v.status == VoucherStatus.new:
            v.status = VoucherStatus.active
            v.first_login_at = v.first_login_at or now
    from .audit import audit

    audit(db, None, "voucher.roam", "voucher", v.id, code=v.code, source=source.name, target=target.name,
          deferred_cleanup=stale)
    db.commit()
    log.info("code %s transféré de %s vers %s", v.code, source.name, target.name)
    return v


def _restore(db: Session, source: Router, v: Voucher, was_disabled: bool) -> None:
    """Annule la désactivation sur le site d'origine (transfert impossible)."""
    if not was_disabled:
        return
    try:
        with router_lock(source.id):
            drv = get_driver(db, source)
            try:
                drv.set_user_disabled(v.code, False)
            finally:
                drv.close()
    except RouterError as e:
        log.error("code %s : réactivation sur %s impossible (%s)", v.code, source.name, e)


def cleanup_stale(db: Session, router: Router, drv, users: dict) -> int:
    """Synchro de l'ancien routeur : supprime les codes transférés ailleurs pendant qu'il était injoignable."""
    done = 0
    for v in db.execute(select(Voucher).where(Voucher.stale_router_id == router.id)).scalars().all():
        try:
            if v.code in users and v.router_id != router.id:
                drv.remove_user(v.code)
            v.stale_router_id = None
            done += 1
        except RouterError as e:
            log.warning("nettoyage du code transféré %s sur %s : %s", v.code, router.name, e)
    return done
