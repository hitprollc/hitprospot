"""Routeur simulé pour le mode démonstration.

Reproduit le comportement du hotspot MikroTik : profils, utilisateurs, sessions actives,
script d'expiration (simulé), quota et temps cumulé. Les clients "se connectent"
aléatoirement avec les codes générés pour rendre le tableau de bord vivant.
L'état est stocké en base (table demo_state) pour être partagé entre API et worker.
"""
from __future__ import annotations

import random
import re
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ..models import DemoState
from .base import (
    ActiveSession,
    HotspotUser,
    HotspotUserSpec,
    ProfileSpec,
    RouterDriverBase,
    RouterError,
    parse_rate,
)

LOGIN_PROBABILITY_PER_MIN = 0.06  # chance qu'un code neuf soit utilisé chaque minute
LOGOUT_PROBABILITY_PER_MIN = 0.03


def _mac() -> str:
    return ":".join(f"{random.randint(0, 255):02X}" for _ in range(6))


class DemoDriver(RouterDriverBase):
    def __init__(self, db: Session, router_id: int, router_name: str = "Demo"):
        self.db = db
        self.router_id = router_id
        self.router_name = router_name
        row = db.get(DemoState, router_id)
        if not row:
            row = DemoState(router_id=router_id, state={})
            db.add(row)
        self.row = row
        st = row.state or {}
        st.setdefault("profiles", {})
        st.setdefault("users", {})
        st.setdefault("active", {})
        st.setdefault("boot", time.time() - 3 * 86400 - 4321)
        st.setdefault("last_tick", time.time())
        st.setdefault("seq", 1)
        st.setdefault("files", {})
        st.setdefault("scripts", {})
        st.setdefault("schedulers", {})
        st.setdefault("log", [])
        st.setdefault("ifaces", {
            "ether1": {"rx": 0, "tx": 0, "running": True, "type": "ether", "mbps": 220},  # Starlink 1
            "ether2": {"rx": 0, "tx": 0, "running": True, "type": "ether", "mbps": 120},  # Starlink 2 (secours)
            "bridge-hotspot": {"rx": 0, "tx": 0, "running": True, "type": "bridge", "mbps": 0},
            "wg-hps": {"rx": 0, "tx": 0, "running": True, "type": "wg", "mbps": 0},
        })
        st.setdefault("ifaces_at", time.time())
        self.st = st

    def _save(self) -> None:
        self.row.state = self.st
        flag_modified(self.row, "state")
        self.db.commit()

    # -- simulation ---------------------------------------------------------
    def tick(self) -> None:
        now = time.time()
        elapsed = max(0.0, min(now - self.st["last_tick"], 3600))
        self.st["last_tick"] = now
        minutes = elapsed / 60
        users, active, profiles = self.st["users"], self.st["active"], self.st["profiles"]

        # trafic + temps de connexion
        for sid, a in list(active.items()):
            u = users.get(a["user"])
            if not u:
                active.pop(sid)
                continue
            rate = profiles.get(u["profile"], {}).get("down_bps", 2_000_000)
            down = int(rate / 8 * elapsed * random.uniform(0.05, 0.35))
            up = int(down * random.uniform(0.08, 0.2))
            a["bytes_out"] += down
            a["bytes_in"] += up
            a["uptime"] += elapsed
            if elapsed >= 1:
                a["rate_down"], a["rate_up"] = int(down * 8 / elapsed), int(up * 8 / elapsed)
            u["bytes_out"] += down
            u["bytes_in"] += up
            u["uptime"] += elapsed
            if random.random() < LOGOUT_PROBABILITY_PER_MIN * minutes:
                active.pop(sid)

        # limites natives (quota, temps cumulé) + expiration "scheduler"
        for name, u in list(users.items()):
            over_bytes = u["limit_bytes"] and (u["bytes_in"] + u["bytes_out"]) >= u["limit_bytes"]
            over_up = u["limit_uptime"] and u["uptime"] >= u["limit_uptime"]
            expired = not u["disabled"] and u.get("exp_ts") and now >= u["exp_ts"]
            if over_bytes or over_up:
                self._drop_sessions(name)
            if expired:
                self._expire(name)

        # nouvelles connexions
        for name, u in users.items():
            if u["disabled"]:
                continue
            fresh = "|first=" not in u["comment"]
            sessions = [a for a in active.values() if a["user"] == name]
            shared = profiles.get(u["profile"], {}).get("shared_users", 1)
            limited = (u["limit_bytes"] and u["bytes_in"] + u["bytes_out"] >= u["limit_bytes"]) or (
                u["limit_uptime"] and u["uptime"] >= u["limit_uptime"]
            )
            if limited or len(sessions) >= shared:
                continue
            p = LOGIN_PROBABILITY_PER_MIN * minutes * (1 if fresh else 4)
            if random.random() < p:
                self._login(name, u)

    def _expire(self, name: str) -> None:
        """Équivalent du script hps-expire : désactive et marque le code (historique persistant)."""
        u = self.st["users"].get(name)
        if u:
            u["disabled"] = True
            if "|expired=" not in u["comment"]:
                u["comment"] += "|expired=" + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        self._drop_sessions(name)

    def _login(self, name: str, u: dict, mac: str | None = None) -> bool:
        """Simule une connexion hotspot. Retourne False si refusée (code désactivé, MAC différente)."""
        prof = self.st["profiles"].get(u["profile"], {})
        mac = mac or u.get("bound_mac") or _mac()
        if u["disabled"]:
            return False
        if u.get("bound_mac") and u["bound_mac"] != mac:
            self.st["log"].append({"id": f"*{len(self.st['log']) + 1:X}", "time": time.strftime("%H:%M:%S"),
                                   "message": f"{name} ({mac}): login failed: invalid mac address"})
            return False
        if prof.get("lock_mac") and "|mac=" not in u["comment"]:
            u["bound_mac"] = mac
            u["comment"] += "|mac=" + mac
        if "|first=" not in u["comment"]:
            first = datetime.now(timezone.utc)
            u["comment"] += "|tz=UTC|first=" + first.strftime("%Y-%m-%d %H:%M:%S")
            m = re.search(r"\|add=(\d+)", u["comment"])
            total = prof.get("validity", 0) + (int(m.group(1)) if m else 0)
            if total:
                exp = first + timedelta(seconds=total)
                u["exp_ts"] = exp.timestamp()
                u["comment"] += f"|xts={int(exp.timestamp())}"
        sid = f"*{self.st['seq']:X}"
        self.st["seq"] += 1
        u["mac"] = mac
        self.st["active"][sid] = {
            "user": name,
            "address": f"10.10.{random.randint(0, 3)}.{random.randint(2, 254)}",
            "mac": mac,
            "uptime": 0,
            "bytes_in": 0,
            "bytes_out": 0,
        }
        return True

    def warm(self, n: int) -> None:
        """Connecte immédiatement n codes neufs (rend la démo vivante dès le départ)."""
        fresh = [k for k, u in self.st["users"].items() if "|first=" not in u["comment"] and not u["disabled"]]
        for name in random.sample(fresh, min(n, len(fresh))):
            self._login(name, self.st["users"][name])
        self._save()

    def _drop_sessions(self, name: str) -> None:
        for sid in [k for k, a in self.st["active"].items() if a["user"] == name]:
            self.st["active"].pop(sid)

    # -- interface ------------------------------------------------------------
    def system_info(self) -> dict:
        self.tick()
        self._save()
        return {
            "identity": f"{self.router_name} (démo)",
            "version": "7.20 (simulé)",
            "board": "hAP ax^2",
            "uptime_seconds": int(time.time() - self.st["boot"]),
            "cpu_load": random.randint(3, 25),
            "free_memory": 800_000_000,
            "total_memory": 1_073_741_824,
        }

    def clock(self) -> dict:
        now = datetime.now(timezone.utc)
        return {"date": now.strftime("%Y-%m-%d"), "time": now.strftime("%H:%M:%S"), "timezone": "UTC"}

    def ensure_profile(self, spec: ProfileSpec) -> None:
        base = spec.rate_limit.split(" ")[0]  # "up/down [rafale] [seuil] [durée] [priorité] [garanti]"
        bps = parse_rate(base.partition("/")[2]) or 2_000_000
        self.st["profiles"][spec.name] = {
            "rate_limit": spec.rate_limit,
            "parent_queue": spec.parent_queue or self.st["profiles"].get(spec.name, {}).get("parent_queue", ""),
            "shared_users": spec.shared_users,
            "validity": spec.validity_seconds,
            "lock_mac": spec.lock_mac,
            "down_bps": bps,
        }
        self._save()

    def delete_profile(self, name: str) -> None:
        self.st["profiles"].pop(name, None)
        self._save()

    def _add(self, spec: HotspotUserSpec) -> None:
        if spec.name in self.st["users"]:
            raise RouterError("failure: already have user with this name")
        if spec.profile not in self.st["profiles"]:
            raise RouterError(f"input does not match any value of profile ({spec.profile})")
        self.st["users"][spec.name] = {
            "password": spec.password,
            "profile": spec.profile,
            "comment": spec.comment,
            "disabled": False,
            "uptime": 0,
            "bytes_in": 0,
            "bytes_out": 0,
            "limit_uptime": spec.limit_uptime_seconds,
            "limit_bytes": spec.limit_bytes_total,
            "mac": "",
            "bound_mac": "",
        }
        m = re.search(r"\|xts=(\d+)", spec.comment)
        if m:  # code transféré déjà en cours : hps-guard l'expire à l'échéance
            self.st["users"][spec.name]["exp_ts"] = int(m.group(1))

    def add_user(self, spec: HotspotUserSpec) -> None:
        self._add(spec)
        self._save()

    def add_users(self, specs):
        res = []
        for s in specs:
            try:
                self._add(s)
                res.append((s.name, None))
            except RouterError as e:
                res.append((s.name, str(e)))
        self._save()
        return res

    def list_users(self) -> list[HotspotUser]:
        self.tick()
        self._save()
        return [
            HotspotUser(
                id=name,
                name=name,
                profile=u["profile"],
                comment=u["comment"],
                disabled=u["disabled"],
                uptime_seconds=int(u["uptime"]),
                bytes_in=u["bytes_in"],
                bytes_out=u["bytes_out"],
                mac=u.get("mac", ""),
            )
            for name, u in self.st["users"].items()
        ]

    def remove_user(self, name: str) -> None:
        self._drop_sessions(name)
        self.st["users"].pop(name, None)
        self._save()

    def set_user_disabled(self, name: str, disabled: bool) -> None:
        if name in self.st["users"]:
            self.st["users"][name]["disabled"] = disabled
            if disabled:
                self._drop_sessions(name)
        self._save()

    def list_active(self) -> list[ActiveSession]:
        self.tick()
        self._save()
        return [
            ActiveSession(
                id=sid,
                user=a["user"],
                address=a["address"],
                mac=a["mac"],
                uptime_seconds=int(a["uptime"]),
                bytes_in=a["bytes_in"],
                bytes_out=a["bytes_out"],
                server="hps-hotspot",
                login_by="http-chap",
            )
            for sid, a in self.st["active"].items()
        ]

    def kick(self, session_id: str) -> None:
        self.st["active"].pop(session_id, None)
        self._save()

    def kick_user(self, name: str) -> None:
        self._drop_sessions(name)
        self._save()

    def ensure_script(self, name: str, source: str, policy: str) -> bool:
        changed = self.st["scripts"].get(name) != source
        self.st["scripts"][name] = source
        self._save()
        return changed

    def ensure_scheduler(self, name, interval, on_event, policy, start_time="startup", comment="") -> bool:
        changed = name not in self.st["schedulers"]
        self.st["schedulers"][name] = {"interval": interval, "on_event": on_event}
        self._save()
        return changed

    def renew_user(self, name, validity_seconds, profile, limit_uptime_seconds, limit_bytes_total, old_validity_seconds):
        """Équivalent du script hps-renew."""
        u = self.st["users"].get(name)
        if not u:
            return "absent"
        if profile not in self.st["profiles"]:
            raise RouterError(f"input does not match any value of profile ({profile})")
        c = u["comment"]
        base = c.split("|", 1)[0]
        mac = re.search(r"\|mac=([^|]*)", c)
        mac_part = f"|mac={mac.group(1)}" if mac else ""
        res = ""
        if "|expired=" in c:
            u.update(disabled=False, comment=base + mac_part, exp_ts=None)
            res = "reset"
        elif (x := re.search(r"\|xts=(\d+)", c)):
            now = int(time.time())
            nx = max(int(x.group(1)), now) + int(validity_seconds)
            u["comment"] = c[:x.start()] + c[x.end():] + f"|xts={nx}"
            u["exp_ts"] = nx
            res = f"extended={nx}"
        else:
            a = re.search(r"\|add=(\d+)", c)
            add = int(old_validity_seconds) + (int(a.group(1)) if a else 0)
            u["comment"] = (c[:a.start()] + c[a.end():] if a else c) + f"|add={add}"
            res = "added"
        u.update(profile=profile, limit_uptime=limit_uptime_seconds, limit_bytes=limit_bytes_total)
        if res != "added":
            u.update(uptime=0, bytes_in=0, bytes_out=0)
        self._save()
        return res

    # --- supervision WAN simulée (mode démonstration uniquement) ---
    def _advance_ifaces(self) -> None:
        now = time.time()
        dt = max(0.0, min(now - self.st.get("ifaces_at", now), 3600))
        self.st["ifaces_at"] = now
        clients = len(self.st["active"])
        for name, i in self.st["ifaces"].items():
            if not i.get("mbps"):
                continue
            share = 0.75 if name == "ether1" else 0.25
            down = (2 + clients * random.uniform(0.4, 1.6)) * share * 1_000_000 / 8  # octets/s
            down = min(down, i["mbps"] * 1_000_000 / 8 * 0.9)
            i["rx"] += int(down * dt)
            i["tx"] += int(down * dt * random.uniform(0.08, 0.15))

    def interface_stats(self):
        self._advance_ifaces()
        self._save()
        return {n: {"rx_bytes": i["rx"], "tx_bytes": i["tx"], "running": i["running"], "disabled": False, "type": i["type"]}
                for n, i in self.st["ifaces"].items()}

    def ping(self, address, count=3, routing_table=""):
        if routing_table:
            link = "ether2" if routing_table.endswith("2") else "ether1"
        else:  # table principale : la route par défaut bascule sur le premier lien disponible
            link = "ether1" if self.st["ifaces"]["ether1"]["running"] else "ether2"
        if not self.st["ifaces"][link]["running"]:
            return {"sent": count, "received": 0, "loss_pct": 100, "avg_ms": None}
        lost = sum(random.random() < 0.02 for _ in range(count))
        base = 32 if link == "ether1" else 41
        return {"sent": count, "received": count - lost, "loss_pct": round(100 * lost / count),
                "avg_ms": round(base + random.uniform(-8, 25), 1) if lost < count else None}

    def routing_tables(self):
        return ["main"] + (["hps-wan1", "hps-wan2"] if self.st.get("multiwan") else [])

    def default_routes(self):
        return [{"gateway": "100.64.0.1", "interface": "ether1", "distance": 1, "active": True, "routing_table": "main", "comment": ""},
                {"gateway": "192.168.1.1", "interface": "ether2", "distance": 2, "active": False, "routing_table": "main", "comment": ""}]

    def dhcp_clients(self):
        return [{"interface": "ether1", "gateway": "100.64.0.1", "address": "100.79.12.34/10", "status": "bound"},
                {"interface": "ether2", "gateway": "192.168.1.1", "address": "192.168.1.20/24", "status": "bound"}]

    def download_test(self, url, timeout=60):
        mbps = random.uniform(60, 180)
        return {"bytes": 25_000_000, "seconds": round(200 / mbps, 2)}

    def unbind_mac(self, name: str) -> None:
        import re

        u = self.st["users"].get(name)
        if u is not None:
            u["bound_mac"] = ""
            u["comment"] = re.sub(r"\|mac=[^|]*", "", u["comment"])
            self._drop_sessions(name)
        self._save()

    # -- bande passante (module 7) ----------------------------------------
    def set_user_profile(self, name: str, profile: str) -> None:
        if name in self.st["users"]:
            self.st["users"][name]["profile"] = profile
            self._save()

    def queues(self) -> list[dict]:
        self.tick()
        self._save()
        out = [dict(q) for q in self.st.setdefault("queues", {}).values()]
        total_up = total_down = 0
        for a in self.st["active"].values():
            prof = self.st["profiles"].get(self.st["users"].get(a["user"], {}).get("profile", ""), {})
            down, up = a.get("rate_down", 0), a.get("rate_up", 0)
            total_down, total_up = total_down + down, total_up + up
            out.append({"name": f"<hotspot-{a['user']}>", "target": f"{a['address']}/32", "parent": prof.get("parent_queue") or "none",
                        "max_limit": prof.get("rate_limit", "").split(" ")[0], "rate_up": up, "rate_down": down,
                        "dynamic": True, "disabled": False})
        for q in out:
            if not q["dynamic"]:
                q["rate_up"], q["rate_down"] = total_up, total_down
        return out

    def ensure_queue(self, name: str, target: str, max_limit: str, comment: str = "") -> None:
        self.st.setdefault("queues", {})[name] = {"name": name, "target": target, "parent": "none", "max_limit": max_limit,
                                                   "rate_up": 0, "rate_down": 0, "dynamic": False, "disabled": False}
        self._save()

    def remove_queue(self, name: str) -> None:
        self.st.setdefault("queues", {}).pop(name, None)
        for p in self.st["profiles"].values():
            if p.get("parent_queue") == name:
                p["parent_queue"] = ""
        self._save()

    def hotspot_interface(self, server: str) -> str:
        return "bridge-hotspot"

    def export_config(self) -> str:
        lines = ["# ROUTEUR SIMULÉ (mode démonstration) : export fictif", "/ip hotspot user profile"]
        lines += [f'add name={n} rate-limit="{p["rate_limit"]}" shared-users={p["shared_users"]}' for n, p in self.st["profiles"].items()]
        lines += ["/system script"] + [f"add name={n}" for n in self.st["scripts"]]
        return "\n".join(lines) + "\n"

    def hotspot_log(self) -> list[dict]:
        return list(self.st["log"][-200:])

    def fetch_file(self, url: str, dst_path: str) -> None:
        self.st["files"][dst_path] = {"url": url, "at": time.time()}
        self._save()
