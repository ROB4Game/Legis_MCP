"""Cache pe disc (SQLite, conținut comprimat zlib) cu TTL per citire."""

from __future__ import annotations

import os
import sqlite3
import threading
import time
import zlib
from pathlib import Path

ACT_TTL = 24 * 3600  # textul actelor
LIST_TTL = 7 * 24 * 3600  # emitenți, tipuri
SEARCH_TTL = 3600  # rezultatele unei căutări (paginare fără cereri noi)


def default_cache_dir() -> Path:
    env = os.environ.get("LEGIS_MD_CACHE_DIR")
    if env:
        return Path(env)
    return Path.home() / ".cache" / "legis_md_mcp"


class DiskCache:
    def __init__(self, path: Path | str | None = None):
        if path is None:
            d = default_cache_dir()
            d.mkdir(parents=True, exist_ok=True)
            path = d / "cache.sqlite"
        self.path = str(path)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value BLOB NOT NULL, created REAL NOT NULL)"
        )
        self._db.commit()

    def get(self, key: str, ttl: float) -> str | None:
        got = self.get_with_time(key, ttl)
        return got[0] if got else None

    def get_with_time(self, key: str, ttl: float | None) -> tuple[str, float] | None:
        """(valoare, momentul salvării); ttl=None ignoră expirarea (rezervă la indisponibilitate)."""
        with self._lock:
            row = self._db.execute("SELECT value, created FROM cache WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        value, created = row
        if ttl is not None and time.time() - created > ttl:
            return None
        return zlib.decompress(value).decode("utf-8"), created

    def set(self, key: str, value: str) -> None:
        blob = zlib.compress(value.encode("utf-8"), 6)
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO cache (key, value, created) VALUES (?, ?, ?)",
                (key, blob, time.time()),
            )
            self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()
