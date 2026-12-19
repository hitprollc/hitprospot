"""Pilote RouterOS v7 via l'API REST (https://<ip-wireguard>/rest).

L'API REST est disponible depuis RouterOS 7.1 (le hAP ax² est livré en v7).
Le trafic passe exclusivement par le tunnel WireGuard ; le service www-ssl du routeur
est restreint au sous-réseau WireGuard par le script de provisionnement.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import httpx

from .base import (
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


class RouterOSDriver(RouterDriverBase):
    def __init__(self, host: str, port: int, username: str, password: str, use_tls: bool = True, timeout: float = 10.0):
        scheme = "https" if use_tls else "http"
        self.base = f"{scheme}://{host}:{port}/rest"
        # Certificat auto-signé du routeur : la confidentialité est assurée par WireGuard.
        self.client = httpx.Client(auth=(username, password), verify=False, timeout=timeout, trust_env=False)

    # -- bas niveau -------------------------------------------------------
    def _req(self, method: str, path: str, json=None, params=None):
        try:
            r = self.client.request(method, f"{self.base}{path}", json=json, params=params)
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

    def list_users(self) -> list[HotspotUser]:
        out = []
        for u in self._req("GET", "/ip/hotspot/user") or []:
            out.append(
                HotspotUser(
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
            )
        return out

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

    # -- fichiers ---------------------------------------------------------
    def fetch_file(self, url: str, dst_path: str) -> None:
        self._req(
            "POST",
            "/tool/fetch",
            json={"url": url, "dst-path": dst_path, "mode": url.split(":", 1)[0], "check-certificate": "no"},
        )
