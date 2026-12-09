"""Lakebase (autoscale Postgres) access: one psycopg 3 pool on the shared ``stryker-demo`` production branch.

* Host: ``GET /api/2.0/postgres/<endpoint>`` -> ``status.hosts.host`` (``PGHOST`` from the app resource as a fallback).
* Password: a short-lived OAuth credential minted per physical connection from a cache that refreshes 5 min
  before expiry (``POST /api/2.0/postgres/credentials``); ``max_lifetime=3000`` keeps connections under the TTL.
* Role: ``PGUSER`` -> ``DATABRICKS_CLIENT_ID`` (the app SP on Apps) -> the CLI user locally.
* ``search_path = <app schema>, public``; ``check=ConnectionPool.check_connection`` (scale-to-zero drops idle conns).
* A small circuit breaker (2 failed acquisitions -> 30 s open) keeps a dead store from stalling every request.
"""
from __future__ import annotations

import calendar
import datetime as dt
import logging
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from backend.core.config import get_settings, workspace_client
from backend.core.errors import StoreUnavailable

log = logging.getLogger("uc07.lakebase")

_TOKEN_CUSHION_S = 300
_MAX_LIFETIME_S = 3000
_PLAIN_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


class _Breaker:
    def __init__(self, threshold: int = 2, cooldown_s: float = 30.0) -> None:
        self.threshold, self.cooldown_s = threshold, cooldown_s
        self.failures, self.opened_at, self.last_error = 0, 0.0, ""
        self._lock = threading.Lock()

    def is_open(self) -> bool:
        with self._lock:
            if self.failures < self.threshold:
                return False
            if time.monotonic() - self.opened_at > self.cooldown_s:
                self.failures = self.threshold - 1      # half-open: one probe
                return False
            return True

    def fail(self, err: str) -> None:
        with self._lock:
            self.failures += 1
            self.last_error = err[:300]
            if self.failures >= self.threshold:
                self.opened_at = time.monotonic()

    def ok(self) -> None:
        with self._lock:
            self.failures, self.last_error = 0, ""


BREAKER = _Breaker()


class _Store:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._host: str | None = None
        self._hostaddr: str | None = None
        self._token: str | None = None
        self._token_exp = 0.0
        self._pool: ConnectionPool | None = None

    def host(self) -> str:
        with self._lock:
            if self._host is None:
                s = get_settings()
                pinned = os.environ.get("UC07_LAKEBASE_HOST")
                if pinned:
                    self._host = pinned
                else:
                    try:
                        res = workspace_client().api_client.do("GET", f"/api/2.0/postgres/{s.endpoint_path}")
                        self._host = res["status"]["hosts"]["host"]
                    except Exception:
                        if os.environ.get("PGHOST"):
                            self._host = os.environ["PGHOST"]
                        else:
                            raise
                self._hostaddr = _fallback_hostaddr(self._host)
            return self._host

    def token(self) -> str:
        with self._lock:
            if self._token is None or time.time() > self._token_exp - _TOKEN_CUSHION_S:
                s = get_settings()
                res = workspace_client().api_client.do(
                    "POST", "/api/2.0/postgres/credentials", body={"endpoint": s.endpoint_path},
                    headers={"Accept": "application/json", "Content-Type": "application/json"})
                if not isinstance(res, dict) or not res.get("token"):
                    raise StoreUnavailable("Lakebase did not return a credential")
                exp = res.get("expiration_time")
                try:
                    t = dt.datetime.fromisoformat(str(exp).replace("Z", "+00:00"))
                    self._token_exp = float(calendar.timegm(t.utctimetuple()))
                except (TypeError, ValueError):
                    self._token_exp = time.time() + 3300
                self._token = str(res["token"])
            return self._token

    def pool(self) -> ConnectionPool:
        with self._lock:
            if self._pool is None:
                s = get_settings()
                store = self
                parts = {"host": self.host(), "port": "5432", "dbname": s.lakebase_database, "user": pg_user(),
                         "sslmode": "require", "connect_timeout": "8", "application_name": s.app_name[:60],
                         "options": f"-c search_path={search_path()}"}
                if self._hostaddr:
                    parts["hostaddr"] = self._hostaddr

                class _TokenConnection(psycopg.Connection):  # type: ignore[type-arg]
                    @classmethod
                    def connect(cls, conninfo: str = "", **kwargs: Any):  # type: ignore[override]
                        kwargs["password"] = store.token()
                        return super().connect(conninfo, **kwargs)

                self._pool = ConnectionPool(
                    psycopg.conninfo.make_conninfo(**parts), connection_class=_TokenConnection,
                    kwargs={"autocommit": True, "row_factory": dict_row}, min_size=1, max_size=8,
                    max_lifetime=_MAX_LIFETIME_S, max_idle=300, timeout=10.0,
                    check=ConnectionPool.check_connection, name="uc07", open=True, reconnect_timeout=60)
            return self._pool

    def close(self) -> None:
        with self._lock:
            pool, self._pool = self._pool, None
            self._token, self._token_exp = None, 0.0
        if pool is not None:
            try:
                pool.close(timeout=2)
            except Exception:  # noqa: BLE001
                log.debug("pool close failed", exc_info=True)


_store = _Store()


def _fallback_hostaddr(host: str) -> str | None:
    """macOS resolvers can fail on Lakebase's long host names: resolve with dig, keep host for TLS SNI."""
    if get_settings().on_databricks_apps:
        return None
    try:
        socket.getaddrinfo(host, 5432)
        return None
    except OSError:
        pass
    dig = shutil.which("dig")
    if not dig:
        return None
    try:
        out = subprocess.run([dig, "+short", host], capture_output=True, text=True, timeout=5).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return None
    return next((x for x in out if x.count(".") == 3 and all(p.isdigit() for p in x.split("."))), None)


def pg_user() -> str:
    for var in ("PGUSER", "DATABRICKS_CLIENT_ID", "UC07_LAKEBASE_USER"):
        if os.environ.get(var):
            return os.environ[var]
    return workspace_client().current_user.me().user_name or ""


def search_path() -> str:
    schema = get_settings().pg_schema
    if not _PLAIN_IDENT.match(schema):
        raise StoreUnavailable(f"invalid Postgres schema name {schema!r}", code="not_configured")
    return f"{schema},public"


@contextmanager
def connection() -> Iterator[psycopg.Connection]:
    """A pooled autocommit connection with dict rows (``with conn.transaction():`` for writes)."""
    if BREAKER.is_open():
        raise StoreUnavailable(f"Lakebase unavailable (circuit open: {BREAKER.last_error or 'repeated failures'})", code="circuit_open")
    try:
        p = _store.pool()
        conn = p.getconn(timeout=10.0)
    except StoreUnavailable as exc:
        BREAKER.fail(exc.detail)
        raise
    except Exception as exc:  # noqa: BLE001
        BREAKER.fail(f"{type(exc).__name__}: {exc}")
        raise StoreUnavailable(f"Lakebase unavailable: {type(exc).__name__}: {str(exc)[:200]}") from exc
    BREAKER.ok()
    try:
        yield conn
    finally:
        try:
            p.putconn(conn)
        except Exception:  # noqa: BLE001
            log.debug("putconn failed", exc_info=True)


def fetch_all(conn: psycopg.Connection, query: Any, params: Any = None) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(query, params)
        return list(cur.fetchall()) if cur.description else []


def fetch_one(conn: psycopg.Connection, query: Any, params: Any = None) -> dict | None:
    rows = fetch_all(conn, query, params)
    return rows[0] if rows else None


def ping() -> float:
    t0 = time.perf_counter()
    with connection() as conn:
        conn.execute("SELECT 1")
    return (time.perf_counter() - t0) * 1000.0


def close() -> None:
    _store.close()
