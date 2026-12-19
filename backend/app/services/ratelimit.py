"""Limiteur simple en mémoire (anti force brute sur la connexion)."""
import threading
import time


class Limiter:
    def __init__(self, max_hits: int, window: int):
        self.max_hits, self.window = max_hits, window
        self.hits: dict[str, list[float]] = {}
        self.lock = threading.Lock()

    def _clean(self, key: str) -> list[float]:
        now = time.time()
        lst = [t for t in self.hits.get(key, []) if now - t < self.window]
        self.hits[key] = lst
        return lst

    def allow(self, key: str) -> bool:
        with self.lock:
            return len(self._clean(key)) < self.max_hits

    def hit(self, key: str) -> None:
        with self.lock:
            self._clean(key).append(time.time())

    def reset(self, key: str) -> None:
        with self.lock:
            self.hits.pop(key, None)


login_limiter = Limiter(max_hits=8, window=600)  # par IP + e-mail
ip_login_limiter = Limiter(max_hits=30, window=600)  # par IP, toutes adresses confondues
