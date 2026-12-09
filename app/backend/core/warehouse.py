"""SQL warehouse client (Statement Execution API).

* ``wait_timeout`` is 5-50 s: we wait server-side then poll until the caller's deadline, then cancel.
* Values are bound as named parameters (``:name``); user input is never interpolated. Identifiers that must
  be inlined (table names) are validated against the estate catalog by the callers.
* ``data_array`` strings are coerced with the manifest's type names. Results are capped by the callers' LIMIT.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import math
import threading
import time
from typing import Any, Callable

from backend.core.config import get_settings, workspace_client

log = logging.getLogger("uc07.warehouse")

_INT = {"INT", "LONG", "SHORT", "BYTE", "INTEGER", "BIGINT", "SMALLINT", "TINYINT"}
_FLOAT = {"DOUBLE", "FLOAT", "REAL"}
_DEC = {"DECIMAL", "NUMERIC"}


class WarehouseError(RuntimeError):
    """kind: not_configured | not_found | permission | timeout | failed."""

    def __init__(self, message: str, kind: str = "failed") -> None:
        super().__init__(message)
        self.kind = kind


def _classify(message: str) -> str:
    m = message.upper()
    if any(k in m for k in ("TABLE_OR_VIEW_NOT_FOUND", "SCHEMA_NOT_FOUND", "CATALOG_NOT_FOUND", "UNRESOLVED_COLUMN", "DOES NOT EXIST")):
        return "not_found"
    if any(k in m for k in ("PERMISSION_DENIED", "INSUFFICIENT_PERMISSIONS", "USER DOES NOT HAVE", "NOT AUTHORIZED", "FORBIDDEN")):
        return "permission"
    return "failed"


def _param(name: str, value: Any):
    from databricks.sdk.service.sql import StatementParameterListItem

    if value is None:
        return StatementParameterListItem(name=name, value=None, type="STRING")
    if isinstance(value, bool):
        return StatementParameterListItem(name=name, value="true" if value else "false", type="BOOLEAN")
    if isinstance(value, int):
        return StatementParameterListItem(name=name, value=str(value), type="BIGINT")
    if isinstance(value, float):
        return StatementParameterListItem(name=name, value=repr(value), type="DOUBLE")
    if isinstance(value, dt.datetime):
        return StatementParameterListItem(name=name, value=value.isoformat(sep=" "), type="TIMESTAMP")
    if isinstance(value, dt.date):
        return StatementParameterListItem(name=name, value=value.isoformat(), type="DATE")
    return StatementParameterListItem(name=name, value=str(value), type="STRING")


def _coerce(raw: Any, type_name: str) -> Any:
    if raw is None:
        return None
    try:
        if type_name in _INT:
            return int(float(raw))
        if type_name in _FLOAT or type_name in _DEC:
            v = float(raw)
            return None if math.isnan(v) or math.isinf(v) else v
        if type_name == "BOOLEAN":
            return str(raw).lower() in ("true", "1")
        if type_name in ("ARRAY", "MAP", "STRUCT"):
            return json.loads(raw)
    except (TypeError, ValueError):
        return raw
    return raw


def query_with_meta(sql: str, params: dict[str, Any] | None = None, timeout_s: int = 50) -> tuple[list[dict], list[dict]]:
    """Run one statement; returns (rows, columns[{name, type}]). Raises WarehouseError."""
    from databricks.sdk.service.sql import Disposition, ExecuteStatementRequestOnWaitTimeout, Format, StatementState

    wid = get_settings().warehouse_id
    if not wid:
        raise WarehouseError("UC07_WAREHOUSE_ID is not configured", kind="not_configured")
    w = workspace_client()
    wait = max(5, min(50, int(timeout_s)))
    try:
        resp = w.statement_execution.execute_statement(
            warehouse_id=wid, statement=sql, parameters=[_param(k, v) for k, v in (params or {}).items()] or None,
            wait_timeout=f"{wait}s", on_wait_timeout=ExecuteStatementRequestOnWaitTimeout.CONTINUE,
            format=Format.JSON_ARRAY, disposition=Disposition.INLINE)
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {str(exc)[:300]}"
        raise WarehouseError(f"warehouse request failed: {msg}", kind=_classify(msg)) from exc
    deadline = time.monotonic() + max(timeout_s, wait)
    while resp.status and resp.status.state in (StatementState.PENDING, StatementState.RUNNING):
        if time.monotonic() > deadline:
            try:
                w.statement_execution.cancel_execution(resp.statement_id)
            except Exception:  # noqa: BLE001
                pass
            raise WarehouseError(f"statement exceeded {timeout_s}s", kind="timeout")
        time.sleep(0.4)
        resp = w.statement_execution.get_statement(resp.statement_id)
    state = resp.status.state if resp.status else None
    if state != StatementState.SUCCEEDED:
        err = getattr(getattr(resp.status, "error", None), "message", None) or str(state)
        raise WarehouseError(f"warehouse statement {getattr(state, 'value', state)}: {err[:400]}", kind=_classify(err))
    cols = list(resp.manifest.schema.columns or []) if resp.manifest and resp.manifest.schema else []
    names = [c.name for c in cols]
    types = [str(getattr(c.type_name, "value", c.type_name) or "STRING").upper() for c in cols]
    data = list((resp.result.data_array if resp.result else None) or [])
    chunk = resp.result.next_chunk_index if resp.result else None
    while chunk is not None:
        part = w.statement_execution.get_statement_result_chunk_n(resp.statement_id, chunk)
        data.extend(part.data_array or [])
        chunk = part.next_chunk_index
    rows = [{names[i]: _coerce(v, types[i]) for i, v in enumerate(row)} for row in data]
    return rows, [{"name": n, "type": t} for n, t in zip(names, types)]


def query(sql: str, params: dict[str, Any] | None = None, timeout_s: int = 50) -> list[dict]:
    return query_with_meta(sql, params, timeout_s)[0]


def ping() -> float:
    t0 = time.perf_counter()
    query("SELECT 1 AS ok", timeout_s=30)
    return (time.perf_counter() - t0) * 1000.0


class TTLCache:
    """Process-local cache for slow, rarely changing reads (estate catalog, table metadata)."""

    def __init__(self, ttl_s: float = 300.0) -> None:
        self.ttl_s = ttl_s
        self._data: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: str, loader: Callable[[], Any]) -> Any:
        now = time.monotonic()
        with self._lock:
            hit = self._data.get(key)
            if hit and now - hit[0] < self.ttl_s:
                return hit[1]
        value = loader()
        with self._lock:
            self._data[key] = (time.monotonic(), value)
        return value

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


CACHE = TTLCache(900.0)
