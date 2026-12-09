"""The ONE read choke point: Lakebase -> warehouse -> labelled synthetic fallback.

Every read endpoint returns an ``Envelope`` ({source, as_of, degraded_reason, data}). A tier that raises is
logged and skipped; the synthetic tier is the deterministic estate generator (``backend.estate.data``) and
always answers, so read endpoints never 500. Writes never go through here: they fail loudly.
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any, Callable

log = logging.getLogger("uc07.reader")


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def envelope(data: Any, source: str, degraded_reason: str | None = None) -> dict:
    return {"source": source, "as_of": now_iso(), "degraded_reason": degraded_reason, "data": data}


def read(name: str, *, lakebase: Callable[[], Any] | None = None, warehouse: Callable[[], Any] | None = None,
         synthetic: Callable[[], Any] | None = None) -> dict:
    reasons: list[str] = []
    for source, fn in (("lakebase", lakebase), ("warehouse", warehouse)):
        if fn is None:
            continue
        try:
            return envelope(fn(), source, "; ".join(reasons) or None)
        except Exception as exc:  # noqa: BLE001 - degrade, never 500
            msg = f"{source}: {type(exc).__name__}: {str(exc)[:240]}"
            log.warning("read %s degraded — %s", name, msg)
            reasons.append(msg)
    if synthetic is not None:
        try:
            return envelope(synthetic(), "synthetic", "; ".join(reasons) or "live stores not configured")
        except Exception as exc:  # noqa: BLE001
            log.exception("synthetic tier failed for %s", name)
            reasons.append(f"synthetic: {type(exc).__name__}: {exc}")
    return envelope(None, "synthetic", "; ".join(reasons) or "no tier available")


def first_ok(*fns: Callable[[], Any]) -> tuple[Any, int]:
    """Run tiers in order and return (value, index of the tier that answered); re-raises the last error."""
    last: Exception | None = None
    for i, fn in enumerate(fns):
        try:
            return fn(), i
        except Exception as exc:  # noqa: BLE001
            last = exc
    raise last if last else RuntimeError("no tier")
