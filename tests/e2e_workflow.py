"""End-to-end workflow on the deployed app, through the UI:
agent finding -> Save as ticket -> confirm -> steward approves the suggestion -> history row; then a failed validation
check -> ticket via the API. Prints the ticket ids for the DB verification query.

    uv run --no-project --with playwright --index-url https://pypi-proxy.dev.databricks.com/simple/ python tests/e2e_workflow.py \
        --base <url> --token-file /tmp/uc07_token --run-id <completed run> --finding 1
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import urllib.request
import uuid
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

SHOTS = pathlib.Path(__file__).resolve().parents[1] / "docs" / "screenshots"


def api(base: str, token: str, method: str, path: str, body=None, headers=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--token-file", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--finding", type=int, default=0)
    a = ap.parse_args()
    base, token = a.base.rstrip("/"), pathlib.Path(a.token_file).read_text().strip()
    host = urlparse(base).netloc
    out = {}
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        ctx = b.new_context(viewport={"width": 1600, "height": 1000})
        ctx.route("**/*", lambda r: r.continue_(headers={**r.request.headers, "authorization": f"Bearer {token}"})
                  if urlparse(r.request.url).netloc == host else r.continue_())
        page = ctx.new_page()
        page.goto(f"{base}/agent/{a.run_id}", wait_until="domcontentloaded")
        page.get_by_test_id("answer").wait_for(timeout=60000)
        page.get_by_test_id("save-ticket").nth(a.finding).click()
        page.get_by_test_id("confirm-ticket").wait_for(timeout=60000)
        page.screenshot(path=str(SHOTS / "workflow-1-confirm-preview.png"))
        if page.get_by_test_id("duplicate-of").count():
            tid = page.get_by_test_id("duplicate-of").locator("a").inner_text().strip()
            print("finding already tracked by", tid)
        else:
            page.get_by_test_id("confirm-create").click()
            page.get_by_test_id("ticket-created").wait_for(timeout=60000)
            tid = re.search(r"DT-\d+", page.get_by_test_id("ticket-created").inner_text()).group(0)
            page.screenshot(path=str(SHOTS / "workflow-2-ticket-created.png"))
            print("created", tid)
        out["agent_ticket"] = tid
        page.goto(f"{base}/tickets/{tid}", wait_until="domcontentloaded")
        page.get_by_test_id("ticket-actions").wait_for(timeout=60000)
        if page.get_by_test_id("action-triage_approve").count():
            page.get_by_test_id("action-triage_approve").click()
            page.get_by_test_id("action-result").wait_for(timeout=60000)
            print("triage:", page.get_by_test_id("action-result").inner_text())
        page.wait_for_timeout(1500)
        page.screenshot(path=str(SHOTS / "workflow-3-triaged-history.png"))
        b.close()
    vr = api(base, token, "POST", "/api/validation/runs", {"mapping_id": "TM-FGL-01"})
    failed = [c for c in vr["checks"] if c["status"] == "fail"]
    print("validation", vr["validation_run_id"], vr["summary"], [c["check_id"] for c in failed])
    key = str(uuid.uuid4())
    prep = api(base, token, "POST", f"/api/validation/runs/{vr['validation_run_id']}/checks/{failed[0]['check_id']}/prepare-ticket",
               headers={"Idempotency-Key": key})
    if prep["token"]:
        made = api(base, token, "POST", "/api/tickets/confirm", {"token": prep["token"]}, {"Idempotency-Key": key})
        out["check_ticket"] = made["ticket"]["ticket_id"]
        again = api(base, token, "POST", "/api/tickets/confirm", {"token": prep["token"]}, {"Idempotency-Key": key})
        print("check ticket", made["ticket"]["ticket_id"], "| replay returns", again["ticket"]["ticket_id"], "replayed =", again["replayed"])
        print("suggested root cause:", made["ticket"]["ai_root_cause"][:160])
    else:
        out["check_ticket"] = prep["duplicate_of"]
        print("check already tracked by", prep["duplicate_of"])
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
