"""Pilote RouterOS v7 via l'API REST (https://<ip-wireguard>/rest).

L'API REST est disponible depuis RouterOS 7.1 (le hAP ax² est livré en v7).
Le trafic passe exclusivement par le tunnel WireGuard ; le service www-ssl du routeur
est restreint au sous-réseau WireGuard par le script de provisionnement.
"""
from __future__ import annotations

import hashlib
import re
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from .base import (
    split_rate,
    ActiveSession,
    HotspotUser,
    HotspotUserSpec,
    ProfileSpec,
    RouterDriverBase,
    RouterError,
    format_ros_duration,
    parse_ros_duration,
)


def _int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def fetch_peer_certificate(host: str, port: int, timeout: float = 10.0) -> tuple[str, str]:
    """Récupère le certificat présenté par le routeur (1re connexion) -> (pem, empreinte sha256).

    Utilisé uniquement pour l'épinglage initial (« trust on first use ») : ensuite chaque
    connexion vérifie que le routeur présente EXACTEMENT ce certificat.
    """
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls:
                der = tls.getpeercert(binary_form=True)
    except OSError as e:
        raise RouterError(f"connexion TLS impossible: {e}") from e
    if not der:
        raise RouterError("le routeur n'a présenté aucun certificat")
    return ssl.DER_cert_to_PEM_cert(der), hashlib.sha256(der).hexdigest()


def pinned_context(pem: str) -> ssl.SSLContext:
    """Contexte TLS qui n'accepte que le certificat épinglé (auto-signé par le routeur).

    Le nom d'hôte n'est pas vérifié (le certificat RouterOS porte le nom « hps-api ») : c'est
    l'identité exacte du certificat qui est contrôlée, ce qui est plus strict.
    """
    ctx = ssl.create_default_context(cadata=pem)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


class RouterOSDriver(RouterDriverBase):
    def __init__(self, host: str, port: int, username: str, password: str, use_tls: bool = True, timeout: float = 10.0,
                 pinned_pem: str = "", insecure: bool = False):
        scheme = "https" if use_tls else "http"
        self.base = f"{scheme}://{host}:{port}/rest"
        verify: ssl.SSLContext | bool = False
        if use_tls and pinned_pem:
            verify = pinned_context(pinned_pem)
        elif use_tls and not insecure:
            raise RouterError("certificat TLS du routeur non épinglé")
        self.client = httpx.Client(auth=(username, password), verify=verify, timeout=timeout, trust_env=False)

    # -- bas niveau -------------------------------------------------------
    def _req(self, method: str, path: str, json=None, params=None, timeout: float | None = None):
        try:
            kw = {"timeout": timeout} if timeout else {}
            r = self.client.request(method, f"{self.base}{path}", json=json, params=params, **kw)
        except httpx.ConnectError as e:
            if "CERTIFICATE_VERIFY_FAILED" in str(e) or "certificate verify failed" in str(e):
                raise RouterError("certificat TLS du routeur différent du certificat épinglé : possible interception, "
                                  "ou certificat régénéré (vérifiez puis réinitialisez l'épinglage dans Routeurs)") from e
            raise RouterError(f"connexion impossible: {e}") from e
        except httpx.HTTPError as e:
            raise RouterError(f"connexion impossible: {e}") from e
        if r.status_code >= 400:
            try:
                data = r.json()
                msg = data.get("detail") or data.get("message") or r.text
            except ValueError:
                msg = r.text
            raise RouterError(f"HTTP {r.status_code}: {msg}")
        if not r.content:
            return None
        return r.json()

    def _find(self, path: str, **query) -> list[dict]:
        return self._req("GET", path, params=query) or []

    def close(self) -> None:
        self.client.close()

    # -- système ----------------------------------------------------------
    def system_info(self) -> dict:
        res = self._req("GET", "/system/resource") or {}
        ident = self._req("GET", "/system/identity") or {}
        return {
            "identity": ident.get("name", ""),
            "version": res.get("version", ""),
            "board": res.get("board-name", ""),
            "uptime_seconds": parse_ros_duration(res.get("uptime")),
            "cpu_load": _int(res.get("cpu-load")),
            "free_memory": _int(res.get("free-memory")),
            "total_memory": _int(res.get("total-memory")),
        }

    def clock(self) -> dict:
        c = self._req("GET", "/system/clock") or {}
        return {"date": c.get("date", ""), "time": c.get("time", ""), "timezone": c.get("time-zone-name", "")}

    # -- profils ----------------------------------------------------------
    def ensure_profile(self, spec: ProfileSpec) -> None:
        body = {
            "name": spec.name,
            "rate-limit": spec.rate_limit,
            "shared-users": str(spec.shared_users),
            "on-login": spec.on_login,
            "add-mac-cookie": "yes",
            "mac-cookie-timeout": spec.mac_cookie_timeout,
            "keepalive-timeout": "2m",
            "status-autorefresh": "1m",
        }
        if spec.parent_queue:
            body["parent-queue"] = spec.parent_queue
        existing = self._find("/ip/hotspot/user/profile", name=spec.name)
        if existing:
            self._req("PATCH", f"/ip/hotspot/user/profile/{existing[0]['.id']}", json=body)
        else:
            self._req("PUT", "/ip/hotspot/user/profile", json=body)

    def delete_profile(self, name: str) -> None:
        for p in self._find("/ip/hotspot/user/profile", name=name):
            self._req("DELETE", f"/ip/hotspot/user/profile/{p['.id']}")

    # -- utilisateurs -----------------------------------------------------
    def add_user(self, spec: HotspotUserSpec) -> None:
        body = {
            "name": spec.name,
            "password": spec.password,
            "profile": spec.profile,
            "server": spec.server or "all",
            "comment": spec.comment,
        }
        if spec.limit_uptime_seconds:
            body["limit-uptime"] = format_ros_duration(spec.limit_uptime_seconds)
        if spec.limit_bytes_total:
            body["limit-bytes-total"] = str(spec.limit_bytes_total)
        self._req("PUT", "/ip/hotspot/user", json=body)

    def add_users(self, specs: list[HotspotUserSpec]) -> list[tuple[str, str | None]]:
        def one(s: HotspotUserSpec):
            try:
                self.add_user(s)
                return (s.name, None)
            except RouterError as e:
                return (s.name, str(e))

        with ThreadPoolExecutor(max_workers=6) as pool:
            return list(pool.map(one, specs))

    @staticmethod
    def _user(u: dict) -> HotspotUser:
        return HotspotUser(
            id=u.get(".id", ""),
            name=u.get("name", ""),
            profile=u.get("profile", ""),
            comment=u.get("comment", ""),
            disabled=u.get("disabled") == "true",
            uptime_seconds=parse_ros_duration(u.get("uptime")),
            bytes_in=_int(u.get("bytes-in")),
            bytes_out=_int(u.get("bytes-out")),
            mac=u.get("mac-address", ""),
        )

    def list_users(self) -> list[HotspotUser]:
        return [self._user(u) for u in self._req("GET", "/ip/hotspot/user") or []]

    def get_user(self, name: str) -> HotspotUser | None:
        found = self._find("/ip/hotspot/user", name=name)
        return self._user(found[0]) if found else None

    def _remove_scheduler(self, name: str) -> None:
        for s in self._find("/system/scheduler", name=f"hps-exp-{name}"):
            self._req("DELETE", f"/system/scheduler/{s['.id']}")

    def remove_user(self, name: str) -> None:
        self.kick_user(name)
        for c in self._find("/ip/hotspot/cookie", user=name):
            self._req("DELETE", f"/ip/hotspot/cookie/{c['.id']}")
        for u in self._find("/ip/hotspot/user", name=name):
            self._req("DELETE", f"/ip/hotspot/user/{u['.id']}")
        self._remove_scheduler(name)

    def set_user_disabled(self, name: str, disabled: bool) -> None:
        for u in self._find("/ip/hotspot/user", name=name):
            self._req("PATCH", f"/ip/hotspot/user/{u['.id']}", json={"disabled": "yes" if disabled else "no"})
        if disabled:
            self.kick_user(name)

    # -- sessions ---------------------------------------------------------
    def list_active(self) -> list[ActiveSession]:
        out = []
        for a in self._req("GET", "/ip/hotspot/active") or []:
            out.append(
                ActiveSession(
                    id=a.get(".id", ""),
                    user=a.get("user", ""),
                    address=a.get("address", ""),
                    mac=a.get("mac-address", ""),
                    uptime_seconds=parse_ros_duration(a.get("uptime")),
                    bytes_in=_int(a.get("bytes-in")),
                    bytes_out=_int(a.get("bytes-out")),
                    server=a.get("server", ""),
                    login_by=a.get("login-by", ""),
                )
            )
        return out

    def kick(self, session_id: str) -> None:
        self._req("POST", "/ip/hotspot/active/remove", json={".id": session_id})

    def kick_user(self, name: str) -> None:
        for a in self._find("/ip/hotspot/active", user=name):
            self._req("POST", "/ip/hotspot/active/remove", json={".id": a[".id"]})

    # -- scripts / scheduler ---------------------------------------------------
    def ensure_script(self, name: str, source: str, policy: str) -> bool:
        body = {"name": name, "source": source, "policy": policy, "comment": "HitProSpot"}
        existing = self._find("/system/script", name=name)
        if existing:
            cur = existing[0]
            if cur.get("source", "").strip() == source.strip() and cur.get("policy", "") == policy:
                return False
            self._req("PATCH", f"/system/script/{cur['.id']}", json=body)
        else:
            self._req("PUT", "/system/script", json=body)
        return True

    def execute(self, script: str) -> str:
        """Exécute un script et renvoie sa sortie (POST /rest/execute avec as-string)."""
        res = self._req("POST", "/execute", json={"script": script, "as-string": ""})
        if isinstance(res, dict):
            return str(res.get("ret", "")).strip()
        return ""

    def renew_user(self, name, validity_seconds, profile, limit_uptime_seconds, limit_bytes_total, old_validity_seconds):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", profile):
            raise RouterError("nom de code ou de profil invalide")
        lu = format_ros_duration(limit_uptime_seconds) if limit_uptime_seconds else "0s"
        script = (
            ':local f [:parse [/system script get hps-renew source]]; '
            f'$f u="{name}" v={int(validity_seconds)} ov={int(old_validity_seconds)} p="{profile}" '
            f'lu={lu} lb={int(limit_bytes_total)}'
        )
        out = self.execute(script)
        if out in ("absent", "reset", "added", "unsynced") or out.startswith("extended="):
            return out
        # sortie non disponible (version RouterOS) : on déduit le résultat de l'état du code
        users = self._find("/ip/hotspot/user", name=name)
        if not users:
            return "absent"
        c = users[0].get("comment", "")
        m = re.search(r"\|xts=(\d+)", c)
        if m:
            return f"extended={m.group(1)}"
        return "added" if "|add=" in c else "reset"

    # -- WAN / supervision ------------------------------------------------
    def interface_stats(self) -> dict[str, dict]:
        out = {}
        for i in self._req("GET", "/interface") or []:
            out[i.get("name", "")] = {"rx_bytes": _int(i.get("rx-byte")), "tx_bytes": _int(i.get("tx-byte")),
                                      "running": i.get("running") == "true", "disabled": i.get("disabled") == "true",
                                      "type": i.get("type", "")}
        return out

    def ping(self, address: str, count: int = 3, routing_table: str = "") -> dict:
        body = {"address": address, "count": str(count), "interval": "200ms"}
        if routing_table:
            body["routing-table"] = routing_table
        res = self._req("POST", "/ping", json=body, timeout=15 + count) or []
        return parse_ping(res, count)

    def routing_tables(self) -> list[str]:
        return [t.get("name", "") for t in self._req("GET", "/routing/table") or []]

    def default_routes(self) -> list[dict]:
        return [{"gateway": r.get("gateway", ""), "interface": r.get("immediate-gw", "").split("%")[-1],
                 "distance": _int(r.get("distance")), "active": r.get("active") == "true",
                 "routing_table": r.get("routing-table", "main"), "comment": r.get("comment", "")}
                for r in self._find("/ip/route", **{"dst-address": "0.0.0.0/0"})]

    def dhcp_clients(self) -> list[dict]:
        return [{"interface": d.get("interface", ""), "gateway": d.get("gateway", ""), "address": d.get("address", ""),
                 "status": d.get("status", "")} for d in self._req("GET", "/ip/dhcp-client") or []]

    def download_test(self, url: str, timeout: float = 60) -> dict:
        started = time.monotonic()
        res = self._req("POST", "/tool/fetch", json={"url": url, "output": "none", "check-certificate": "no"},
                        timeout=timeout) or []
        elapsed = time.monotonic() - started  # la durée RouterOS est arrondie à la seconde
        last = res[-1] if isinstance(res, list) and res else (res if isinstance(res, dict) else {})
        if last.get("status") not in ("finished", None):
            raise RouterError(f"test de débit : {last.get('status')}")
        return {"bytes": _int(last.get("downloaded")) * 1024, "seconds": max(elapsed, 0.1)}

    # -- bande passante (module 7) ----------------------------------------
    def set_user_profile(self, name: str, profile: str) -> None:
        for u in self._find("/ip/hotspot/user", name=name):
            self._req("PATCH", f"/ip/hotspot/user/{u['.id']}", json={"profile": profile})

    def queues(self) -> list[dict]:
        out = []
        for q in self._req("GET", "/queue/simple") or []:
            up, down = split_rate(q.get("rate"))
            out.append({"name": q.get("name", ""), "target": q.get("target", ""), "parent": q.get("parent", "none"),
                        "max_limit": q.get("max-limit", ""), "rate_up": up, "rate_down": down,
                        "dynamic": q.get("dynamic") == "true", "disabled": q.get("disabled") == "true"})
        return out

    def ensure_queue(self, name: str, target: str, max_limit: str, comment: str = "") -> None:
        body = {"name": name, "target": target, "max-limit": max_limit, "comment": comment}
        existing = self._find("/queue/simple", name=name)
        if existing:
            self._req("PATCH", f"/queue/simple/{existing[0]['.id']}", json=body)
        else:
            self._req("PUT", "/queue/simple", json=body)

    def remove_queue(self, name: str) -> None:
        for q in self._find("/queue/simple", name=name):
            self._req("DELETE", f"/queue/simple/{q['.id']}")

    def export_config(self) -> str:
        # RouterOS v7 : /export masque les secrets par défaut (show-sensitive non demandé)
        out = self.execute("/export")
        if not out:
            raise RouterError("export vide")
        return out

    def hotspot_interface(self, server: str) -> str:
        for h in self._find("/ip/hotspot", name=server):
            return h.get("interface", "")
        return ""

    def ensure_scheduler(self, name: str, interval: str, on_event: str, policy: str, start_time: str = "startup",
                         comment: str = "") -> bool:
        body = {"name": name, "interval": interval, "on-event": on_event, "policy": policy,
                "start-time": start_time, "comment": comment, "disabled": "no"}
        existing = self._find("/system/scheduler", name=name)
        if existing:
            cur = existing[0]
            if cur.get("on-event") == on_event and cur.get("disabled") != "true":
                return False
            self._req("PATCH", f"/system/scheduler/{cur['.id']}", json=body)
        else:
            self._req("PUT", "/system/scheduler", json=body)
        return True

    def unbind_mac(self, name: str) -> None:
        for u in self._find("/ip/hotspot/user", name=name):
            comment = re.sub(r"\|mac=[^|]*", "", u.get("comment", ""))
            self._req("PATCH", f"/ip/hotspot/user/{u['.id']}", json={"mac-address": "00:00:00:00:00:00", "comment": comment})
        self.kick_user(name)

    def hotspot_log(self) -> list[dict]:
        out = []
        for e in self._req("GET", "/log") or []:
            if "hotspot" in e.get("topics", ""):
                out.append({"id": e.get(".id", ""), "time": e.get("time", ""), "message": e.get("message", "")})
        return out

    def address_list(self, list_name: str) -> list[dict]:
        return [{"address": a.get("address", ""), "comment": a.get("comment", ""), "timeout": a.get("timeout", "")}
                for a in self._find("/ip/firewall/address-list", list=list_name)]

    def read(self, path: str):
        return self._req("GET", path) or []

    # -- fichiers ---------------------------------------------------------
    def fetch_file(self, url: str, dst_path: str) -> None:
        self._req(
            "POST",
            "/tool/fetch",
            json={"url": url, "dst-path": dst_path, "mode": url.split(":", 1)[0], "check-certificate": "no"},
        )


def _ms(v) -> float | None:
    """« 12ms345us » / « 1s2ms » / « 12.3 » -> millisecondes."""
    if v in (None, ""):
        return None
    v = str(v)
    if re.fullmatch(r"[\d.]+", v):
        return float(v)
    total = 0.0
    for num, unit in re.findall(r"([\d.]+)(ms|us|s)", v):
        total += float(num) * {"s": 1000, "ms": 1, "us": 0.001}[unit]
    return round(total, 2)


def parse_ping(res, count: int) -> dict:
    """Résumé d'un /ping REST : la dernière ligne porte sent / received / packet-loss / avg-rtt."""
    rows = res if isinstance(res, list) else [res]
    last = rows[-1] if rows else {}
    sent = _int(last.get("sent")) or count
    received = _int(last.get("received"))
    loss = _int(last.get("packet-loss")) if last.get("packet-loss") not in (None, "") else round(100 * (1 - received / sent))
    return {"sent": sent, "received": received, "loss_pct": loss, "avg_ms": _ms(last.get("avg-rtt")) if received else None}
