"""Playwright smoke of every page (local or deployed). Screenshots -> docs/screenshots/.

    uv run --no-project --with playwright --index-url https://pypi-proxy.dev.databricks.com/simple/ python tests/e2e_smoke.py \
        --base https://<app-url> --token-file /tmp/uc07_token

The bearer token (OAuth profile) is added via context.route ONLY for requests to the app host.
Exit code 1 when a page fails to render or the app logs console errors.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
SHOTS = ROOT / "docs" / "screenshots"

PAGES = [
    ("how-it-works", "/how-it-works", "flow-card"),
    ("agent-console", "/agent", "suggestions"),
    ("legacy-logic", "/legacy/ART-INFA-002", "logic-table"),
    ("lineage", "/lineage", "flow-graph"),
    ("key-validation", "/keys?table=gold_inventory_daily", "key-profile"),
    ("impact-analysis", "/impact", "impact-summary"),
    ("validation-runs", "/validation?mapping=TM-O2C-02", "suite"),
    ("tickets", "/tickets", "ticket-list"),
    ("data-model", "/data-model", "er-card"),
    ("admin", "/admin", "grants"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8070")
    ap.add_argument("--token-file", default=None)
    ap.add_argument("--run-id", default=None, help="agent run to screenshot")
    ap.add_argument("--ticket", default=None)
    args = ap.parse_args()
    base = args.base.rstrip("/")
    host = urlparse(base).netloc
    token = pathlib.Path(args.token_file).read_text().strip() if args.token_file else None
    SHOTS.mkdir(parents=True, exist_ok=True)
    results, console_errors = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=1)
        if token:
            def add_auth(route):
                if urlparse(route.request.url).netloc == host:
                    route.continue_(headers={**route.request.headers, "authorization": f"Bearer {token}"})
                else:
                    route.continue_()
            ctx.route("**/*", add_auth)
        page = ctx.new_page()
        page.on("console", lambda m: console_errors.append({"page": page.url, "text": m.text}) if m.type == "error" else None)
        page.on("pageerror", lambda e: console_errors.append({"page": page.url, "text": f"pageerror: {e}"}))
        extra = list(PAGES)
        if args.run_id:
            extra.append(("agent-run", f"/agent/{args.run_id}", "answer"))
        if args.ticket:
            extra.append(("ticket-detail", f"/tickets/{args.ticket}", "ticket-history"))
        for name, path, testid in extra:
            t0 = time.time()
            ok, err = True, None
            try:
                page.goto(base + path, wait_until="domcontentloaded", timeout=60000)
                page.get_by_test_id(testid).first.wait_for(state="visible", timeout=90000)
                page.wait_for_timeout(1500)
                if page.get_by_test_id("error-boundary").count():
                    ok, err = False, "error boundary rendered"
            except Exception as exc:  # noqa: BLE001
                ok, err = False, f"{type(exc).__name__}: {str(exc)[:200]}"
            page.screenshot(path=str(SHOTS / f"{name}.png"), full_page=False)
            pill = page.get_by_test_id("source-pill").first
            source = pill.get_attribute("data-source") if pill.count() else None
            results.append({"page": name, "path": path, "ok": ok, "error": err, "source": source, "seconds": round(time.time() - t0, 1)})
            print(f"{'OK ' if ok else 'FAIL'} {name:16} {path:40} source={source} {results[-1]['seconds']}s {err or ''}")
        # ER explorer: walk the four levels
        try:
            page.goto(base + "/data-model", wait_until="domcontentloaded")
            page.get_by_test_id("er-card").wait_for(timeout=60000)
            for lvl in ("Domains", "Entities", "Columns"):
                page.get_by_role("radio", name=lvl).click()
                page.wait_for_timeout(1200)
                page.screenshot(path=str(SHOTS / f"data-model-{lvl.lower()}.png"))
            results.append({"page": "er-levels", "ok": True})
            print("OK  er-levels        Domains / Entities / Columns")
        except Exception as exc:  # noqa: BLE001
            results.append({"page": "er-levels", "ok": False, "error": str(exc)[:200]})
            print(f"FAIL er-levels {exc}")
        # Legacy explorer: logic diff tab
        try:
            page.goto(base + "/legacy/ART-INFA-002", wait_until="domcontentloaded")
            page.get_by_role("radio", name="Legacy vs migrated").click()
            page.get_by_test_id("logic-finding").first.wait_for(timeout=60000)
            page.screenshot(path=str(SHOTS / "legacy-vs-migrated.png"))
            results.append({"page": "logic-diff", "ok": True})
            print("OK  logic-diff       Legacy vs migrated tab")
        except Exception as exc:  # noqa: BLE001
            results.append({"page": "logic-diff", "ok": False, "error": str(exc)[:200]})
            print(f"FAIL logic-diff {exc}")
        # View as role (admin demo switcher): as a viewer the agent cannot be started
        try:
            page.goto(base + "/agent", wait_until="domcontentloaded")
            page.get_by_test_id("view-as").wait_for(timeout=60000)
            page.get_by_test_id("view-as").select_option("viewer")
            page.wait_for_timeout(2000)
            disabled = page.get_by_test_id("send").is_disabled()
            page.screenshot(path=str(SHOTS / "view-as-viewer.png"))
            page.get_by_test_id("view-as").select_option("")
            results.append({"page": "view-as", "ok": disabled})
            print(f"{'OK ' if disabled else 'FAIL'} view-as         viewer cannot start the agent")
        except Exception as exc:  # noqa: BLE001
            results.append({"page": "view-as", "ok": False, "error": str(exc)[:200]})
            print(f"FAIL view-as {exc}")
        # Legacy explorer: business explanation (cached in Lakebase)
        try:
            page.goto(base + "/legacy/ART-INFA-002", wait_until="domcontentloaded")
            page.get_by_role("radio", name="Business explanation").click()
            page.get_by_test_id("explanation").wait_for(timeout=60000)
            page.wait_for_timeout(800)
            page.screenshot(path=str(SHOTS / "legacy-explanation.png"))
            results.append({"page": "explanation", "ok": True})
            print("OK  explanation      Business explanation tab")
        except Exception as exc:  # noqa: BLE001
            results.append({"page": "explanation", "ok": False, "error": str(exc)[:200]})
            print(f"FAIL explanation {exc}")
        browser.close()
    app_errors = [e for e in console_errors if host in (e["page"] or "") and "favicon" not in e["text"]]
    (ROOT / "docs" / "e2e_smoke_result.json").write_text(json.dumps({"base": base, "results": results, "console_errors": app_errors}, indent=1))
    print(f"\n{sum(r['ok'] for r in results)}/{len(results)} passed · {len(app_errors)} console errors from the app")
    for e in app_errors[:20]:
        print("  console:", e["page"], e["text"][:200])
    return 0 if all(r["ok"] for r in results) and not app_errors else 1


if __name__ == "__main__":
    sys.exit(main())
