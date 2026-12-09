"""Who is calling, and as which role.

On Databricks Apps the proxy authenticates the user and injects ``X-Forwarded-Email``; locally ``UC07_LOCAL_USER``
stands in. A request without the header on Apps is anonymous (viewer), never the app service principal.
Roles live in Lakebase (role_grants); the deployer / ``UC07_BOOTSTRAP_ADMINS`` are admins from the first request.
Admins may send ``X-UC07-View-As: <role>`` to walk another persona (the real identity is kept for audit).
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from fastapi import Request

from backend.core import lakebase
from backend.core.config import get_settings
from backend.core.errors import Forbidden

ROLES = ("viewer", "engineer", "steward", "admin")
RANK = {r: i for i, r in enumerate(ROLES)}
EMAIL_RE = re.compile(r"^[^@\s\"'<>\\,;]+@[^@\s\"'<>\\,;]+\.[^@\s\"'<>\\,;]+$")
ANONYMOUS = "anonymous@unknown"

CAPABILITIES = {
    "read": "viewer", "run_agent": "engineer", "run_validation": "engineer", "propose_ticket": "engineer", "explain_artifact": "engineer",
    "ticket_work": "engineer", "triage": "steward", "verify": "steward", "assign": "steward", "admin": "admin",
}


@dataclass
class Actor:
    email: str
    roles: list[str] = field(default_factory=list)
    view_as: str | None = None
    source: str = "lakebase"

    @property
    def real_role(self) -> str:
        return max(self.roles, key=lambda r: RANK[r]) if self.roles else "viewer"

    @property
    def role(self) -> str:
        return self.view_as or self.real_role

    @property
    def is_admin(self) -> bool:
        return self.real_role == "admin"

    def can(self, capability: str) -> bool:
        return RANK[self.role] >= RANK[CAPABILITIES[capability]]

    def require(self, capability: str) -> None:
        if not self.can(capability):
            raise Forbidden(f"'{capability}' needs the {CAPABILITIES[capability]} role; you are acting as {self.role}.", code="role_required")

    def public(self) -> dict:
        return {"email": self.email, "roles": self.roles, "real_role": self.real_role, "role": self.role, "view_as": self.view_as,
                "is_admin": self.is_admin, "roles_source": self.source,
                "can": {k: self.can(k) for k in CAPABILITIES}}


_role_cache: dict[str, tuple[float, list[str], str]] = {}


def roles_for(email: str) -> tuple[list[str], str]:
    hit = _role_cache.get(email)
    if hit and time.monotonic() - hit[0] < 20:
        return hit[1], hit[2]
    s = get_settings()
    roles: set[str] = set()
    source = "lakebase"
    if email in s.bootstrap_admins:
        roles.add("admin")
    try:
        with lakebase.connection() as conn:
            rows = lakebase.fetch_all(conn, f"SELECT role FROM {s.pg_schema}.role_grants WHERE email = %s", (email,))
        roles |= {r["role"] for r in rows}
    except Exception:  # noqa: BLE001 - roles degrade to bootstrap-only, reads still work
        source = "bootstrap_only"
    out = sorted(roles, key=lambda r: RANK[r])
    _role_cache[email] = (time.monotonic(), out, source)
    return out, source


def invalidate_roles(email: str | None = None) -> None:
    if email:
        _role_cache.pop(email, None)
    else:
        _role_cache.clear()


def actor_from_request(request: Request) -> Actor:
    s = get_settings()
    email = (request.headers.get("x-forwarded-email") or "").strip().lower()
    if not email or not EMAIL_RE.match(email):
        email = s.local_user if (s.local_user and not s.on_databricks_apps) else ANONYMOUS
    roles, source = roles_for(email) if email != ANONYMOUS else ([], "anonymous")
    actor = Actor(email=email, roles=roles, source=source)
    va = (request.headers.get("x-uc07-view-as") or "").strip().lower()
    if va and va in ROLES and actor.is_admin and va != actor.real_role:
        actor.view_as = va
    return actor


def current_actor(request: Request) -> Actor:
    return actor_from_request(request)
