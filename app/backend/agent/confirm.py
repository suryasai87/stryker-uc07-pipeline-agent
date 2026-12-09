"""HMAC-signed, short-lived, one-use confirmation tokens for agent-proposed writes (discrepancy tickets).

The token binds actor, source (agent finding or validation check), the draft's fingerprint, the idempotency key
and an expiry. The key comes from a Databricks secret app resource (``UC07_CONFIRM_KEY``); locally a process-private
random key is used. One use is enforced by the database (unique index on tickets.confirmation_token_id), not here.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid

from backend.core.config import get_settings
from backend.core.errors import BadRequest, Forbidden, StoreUnavailable

DEFAULT_TTL_S = 600
_LOCAL_KEY = secrets.token_bytes(32)


def _key() -> bytes:
    s = get_settings()
    if s.confirm_key:
        return s.confirm_key.encode("utf-8")
    if s.on_databricks_apps:
        raise StoreUnavailable("confirmation key secret is not configured (UC07_CONFIRM_KEY); writes are disabled", code="confirm_key_missing")
    return _LOCAL_KEY


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def issue(claims: dict, ttl_s: int = DEFAULT_TTL_S) -> tuple[str, dict]:
    ttl = max(30, min(int(ttl_s), 3600))
    body = {**claims, "jti": str(uuid.uuid4()), "exp": int(time.time()) + ttl}
    payload = _b64(json.dumps(body, sort_keys=True, separators=(",", ":")).encode())
    sig = _b64(hmac.new(_key(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}", body


def verify(token: str, actor_email: str) -> dict:
    try:
        payload, sig = (token or "").split(".", 1)
    except ValueError as exc:
        raise BadRequest("malformed confirmation token", code="token_invalid") from exc
    good = _b64(hmac.new(_key(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(good, sig):
        raise BadRequest("confirmation token signature is invalid", code="token_invalid")
    body = json.loads(_unb64(payload))
    if int(body.get("exp", 0)) < time.time():
        raise BadRequest("confirmation expired: prepare the ticket again", code="token_expired")
    if body.get("actor") != actor_email:
        raise Forbidden("this confirmation was issued to another user", code="token_actor")
    return body
