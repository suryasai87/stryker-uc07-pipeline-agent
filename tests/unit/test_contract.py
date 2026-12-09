"""API contract with fakes: reads never 500 (Lakebase down -> labelled envelopes), writes fail loudly, roles enforced."""
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.core import lakebase
from backend.core.errors import StoreUnavailable


@pytest.fixture()
def client(monkeypatch):
    import contextlib

    @contextlib.contextmanager
    def down():
        raise StoreUnavailable("Lakebase down (test)")
        yield  # pragma: no cover
    monkeypatch.setattr(lakebase, "connection", down)
    monkeypatch.setenv("UC07_SKIP_MIGRATIONS", "1")
    from backend.core import identity
    identity._role_cache.clear()
    import app as app_module
    with TestClient(app_module.app) as c:
        yield c


READS = ["/api/health", "/api/me", "/api/overview", "/api/artifacts", "/api/artifacts/ART-INFA-002", "/api/mappings",
         "/api/mappings/TM-O2C-02/compare", "/api/lineage/overview", "/api/lineage/graph?ref=gold_gl_balance",
         "/api/lineage/column?table=gold_gl_balance&column=balance_usd", "/api/keys/tables", "/api/keys/profile?table=gold_gl_balance",
         "/api/impact/targets", "/api/impact?kind=column&target=gold_sales_order_fact.customer_key", "/api/validation/suites/TM-INV-01",
         "/api/validation/runs", "/api/agent/suggestions", "/api/agent/runs", f"/api/agent/runs/{uuid.uuid4()}", "/api/tickets",
         "/api/tickets/DT-1001", "/api/notifications/outbox", "/api/admin/users", "/api/admin/audit", "/api/platform/resources",
         "/api/data-model", "/api/validation/runs/VR-00000000"]


@pytest.mark.parametrize("path", READS)
def test_reads_never_500(client, path):
    r = client.get(path)
    assert r.status_code < 500, (path, r.status_code, r.text[:200])


def test_degraded_reads_are_labelled(client):
    body = client.get("/api/tickets").json()
    assert body["source"] == "synthetic" and "lakebase" in body["degraded_reason"]
    est = client.get("/api/artifacts").json()
    assert est["source"] == "synthetic" and len(est["data"]["artifacts"]) == 11
    assert client.get("/api/data-model").json()["data"]["lakebase"]["tables"]


def test_writes_fail_loudly(client):
    rid = str(uuid.uuid4())
    assert client.post("/api/agent/runs", json={"run_id": rid, "prompt": "hello there"}).status_code == 503
    assert client.post("/api/tickets/confirm", json={"token": "x" * 30}).status_code == 400          # missing Idempotency-Key
    assert client.post("/api/admin/grants", json={"email": "a@b.co", "role": "boss", "reason": "xyz"}).status_code == 400
    assert client.post("/api/tickets/DT-1/actions/fly", json={"expected_version": 1}).status_code == 400


def test_roles_are_enforced(client, monkeypatch):
    from backend.core import identity
    monkeypatch.setattr(identity, "roles_for", lambda email: ([], "lakebase"))
    h = {"X-Forwarded-Email": "viewer@example.com"}
    assert client.get("/api/me", headers=h).json()["role"] == "viewer"
    r = client.post("/api/agent/runs", json={"run_id": str(uuid.uuid4()), "prompt": "hello there"}, headers=h)
    assert r.status_code == 403 and r.json()["code"] == "role_required"
    assert client.post("/api/validation/runs", json={"mapping_id": "TM-O2C-02"}, headers=h).status_code == 403
    # a non-admin cannot use view-as to escalate
    assert client.get("/api/me", headers={**h, "X-UC07-View-As": "admin"}).json()["role"] == "viewer"


def test_admin_view_as_lowers_capabilities(client):
    me = client.get("/api/me", headers={"X-UC07-View-As": "viewer"}).json()
    assert me["real_role"] == "admin" and me["role"] == "viewer" and me["can"]["run_agent"] is False
