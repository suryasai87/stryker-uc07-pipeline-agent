"""Offline fixtures: no workspace, no warehouse, no Lakebase. The estate comes from the deterministic generator and
the bundled artifacts (the same synthetic tier the app falls back to)."""
from __future__ import annotations

import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))
os.environ.update({"UC07_CATALOG": "cat", "UC07_SCHEMA": "uc07", "UC07_PG_SCHEMA": "uc07", "UC07_WAREHOUSE_ID": "",
                   "UC07_BOOTSTRAP_ADMINS": "admin@example.com", "UC07_LOCAL_USER": "admin@example.com"})
os.environ.pop("DATABRICKS_APP_NAME", None)

import pytest  # noqa: E402

from backend.analysis import estate_repo, lineage  # noqa: E402
from backend.core.warehouse import CACHE  # noqa: E402


def _bundled(artifact: dict):
    text = estate_repo._bundled_path(artifact).read_text(encoding="utf-8")
    return estate_repo._render(text), "synthetic", "offline test"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    CACHE.clear()
    estate_repo._parsed.clear()
    est = estate_repo._synthetic_estate("offline test")
    monkeypatch.setattr(estate_repo, "load_estate", lambda: est)
    tables = estate_repo._synthetic_tables()
    monkeypatch.setattr(estate_repo, "load_tables", lambda: (tables, "synthetic", "offline test"))
    monkeypatch.setattr(estate_repo, "artifact_text", _bundled)
    monkeypatch.setattr(estate_repo, "prefetch_artifacts", lambda: None)
    monkeypatch.setattr(lineage, "uc_lineage", lambda: {"status": "unavailable", "source": None, "reason": "offline",
                                                         "table_edges": [], "column_edges": []})
    yield
    CACHE.clear()
