"""Interface commune des pilotes de routeur (RouterOS réel ou simulateur de démonstration)."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


class RouterError(Exception):
    pass


@dataclass
class ProfileSpec:
    name: str
    rate_limit: str  # "upload/download" vu du client, ex "1M/2M"
    shared_users: int
    validity_seconds: int
    on_login: str
    mac_cookie_timeout: str = "1d"
    lock_mac: bool = False


@dataclass
class HotspotUserSpec:
    name: str
    password: str
    profile: str
    comment: str
    server: str = "all"
    limit_uptime_seconds: int = 0
    limit_bytes_total: int = 0


@dataclass
class HotspotUser:
    id: str
    name: str
    profile: str
    comment: str
    disabled: bool
    uptime_seconds: int
    bytes_in: int
    bytes_out: int
    mac: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class ActiveSession:
    id: str
    user: str
    address: str
    mac: str
    uptime_seconds: int
    bytes_in: int
    bytes_out: int
    server: str = ""
    login_by: str = ""


class RouterDriverBase(ABC):
    @abstractmethod
    def system_info(self) -> dict: ...

    @abstractmethod
    def ensure_profile(self, spec: ProfileSpec) -> None: ...

    @abstractmethod
    def delete_profile(self, name: str) -> None: ...

    @abstractmethod
    def add_user(self, spec: HotspotUserSpec) -> None: ...

    def add_users(self, specs: list[HotspotUserSpec]) -> list[tuple[str, str | None]]:
        """Ajoute plusieurs utilisateurs. Retourne [(nom, erreur|None)]."""
        results: list[tuple[str, str | None]] = []
        for s in specs:
            try:
                self.add_user(s)
                results.append((s.name, None))
            except RouterError as e:
                results.append((s.name, str(e)))
        return results

    @abstractmethod
    def list_users(self) -> list[HotspotUser]: ...

    @abstractmethod
    def remove_user(self, name: str) -> None: ...

    @abstractmethod
    def set_user_disabled(self, name: str, disabled: bool) -> None: ...

    @abstractmethod
    def list_active(self) -> list[ActiveSession]: ...

    @abstractmethod
    def kick(self, session_id: str) -> None: ...

    @abstractmethod
    def kick_user(self, name: str) -> None: ...

    @abstractmethod
    def fetch_file(self, url: str, dst_path: str) -> None: ...

    @abstractmethod
    def clock(self) -> dict: ...

    # --- scripts & planificateur (expiration autonome sur le routeur) ---
    @abstractmethod
    def ensure_script(self, name: str, source: str, policy: str) -> bool:
        """Crée / met à jour un script /system script. Retourne True si modifié."""

    @abstractmethod
    def ensure_scheduler(self, name: str, interval: str, on_event: str, policy: str, start_time: str = "startup",
                         comment: str = "") -> bool: ...

    # --- anti-partage ---
    @abstractmethod
    def renew_user(self, name: str, validity_seconds: int, profile: str, limit_uptime_seconds: int,
                   limit_bytes_total: int, old_validity_seconds: int) -> str:
        """Renouvelle un code sur le routeur (script hps-renew).

        Retourne « absent », « reset », « added », « unsynced » ou « extended=<epoch> ».
        """
        raise NotImplementedError

    def unbind_mac(self, name: str) -> None:
        """Délie le code de l'appareil (il se liera au prochain appareil qui se connecte)."""

    def hotspot_log(self) -> list[dict]:
        """Entrées récentes du journal hotspot : [{id, time, message}]."""
        return []

    def address_list(self, list_name: str) -> list[dict]:
        """Entrées d'une address-list du pare-feu : [{address, comment, timeout}]."""
        return []

    def read(self, path: str) -> list[dict] | dict:
        """Lecture brute de configuration (audit de sécurité)."""
        raise RouterError("lecture non disponible")

    # --- supervision WAN (modules Starlink / multi-WAN) ---
    def interface_stats(self) -> dict[str, dict]:
        """{nom: {rx_bytes, tx_bytes, running, disabled, type}} (compteurs cumulés)."""
        raise RouterError("supervision non disponible")

    def ping(self, address: str, count: int = 3, routing_table: str = "") -> dict:
        """{sent, received, loss_pct, avg_ms} ; routing_table : sortie par un lien WAN précis."""
        raise RouterError("ping non disponible")

    def routing_tables(self) -> list[str]:
        return []

    def default_routes(self) -> list[dict]:
        return []

    def dhcp_clients(self) -> list[dict]:
        return []

    def download_test(self, url: str, timeout: float = 60) -> dict:
        """Télécharge url sans l'enregistrer : {bytes, seconds}."""
        raise RouterError("test de débit non disponible")

    def close(self) -> None:  # pragma: no cover
        pass


_DUR_RE = re.compile(r"(\d+)([wdhms])")


def parse_ros_duration(value: str | None) -> int:
    """Convertit une durée RouterOS ("1w2d3h4m5s", "1d02:03:04", "02:03:04") en secondes."""
    if not value:
        return 0
    value = value.strip()
    total = 0
    if ":" in value:
        days = 0
        m = re.match(r"(?:(\d+)w)?(?:(\d+)d)?(\d+):(\d+):(\d+)", value)
        if m:
            w, d, h, mi, s = (int(x) if x else 0 for x in m.groups())
            days = w * 7 + d
            return days * 86400 + h * 3600 + mi * 60 + s
    mult = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}
    for num, unit in _DUR_RE.findall(value):
        total += int(num) * mult[unit]
    return total


def format_ros_duration(seconds: int) -> str:
    """Secondes -> format RouterOS ("1d02:03:04")."""
    seconds = max(int(seconds), 0)
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    return f"{d}d{h:02}:{m:02}:{s:02}" if d else f"{h:02}:{m:02}:{s:02}"
