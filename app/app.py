"""Stryker UC07 pipeline agent: FastAPI monolith serving /api/* and the built React UI from ./static.

Databricks Apps runs ``python app.py``; the port comes from DATABRICKS_APP_PORT. Startup (as the app service
principal): idempotent Lakebase migrations + seed-if-empty, write-boundary index self-check, recovery of interrupted
agent runs, cache warm-up, and a 15-minute SLA / outbox loop. None of these block serving or crash the app.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend import api
from backend.core.errors import AppError
from backend.core.reader import envelope

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("uc07.app")
STATIC_DIR = Path(__file__).parent / "static"
STARTUP: dict = {"migrations": None, "recovered_runs": None, "warm": None, "errors": []}


def _startup_work() -> None:
    from backend.agent import redaction, runner
    from backend.core import migrations
    from backend.estate import data as estate_data

    names = [c[1] for c in estate_data.CUSTOMERS] + [u[0] for u in estate_data.CUSTOMER_UPDATES.values()] + [estate_data.DELETED_CUSTOMER[1]]
    redaction.register_customer_names(names + [estate_data._initcap(n) for n in names])
    for attempt in range(5 if os.environ.get("UC07_SKIP_MIGRATIONS") != "1" else 0):
        try:
            STARTUP["migrations"] = migrations.migrate()
            log.info("migrations: %s", STARTUP["migrations"])
            STARTUP["recovered_runs"] = runner.recover()
            break
        except Exception as exc:  # noqa: BLE001 - reads degrade; retry
            STARTUP["errors"].append(f"migrate attempt {attempt + 1}: {type(exc).__name__}: {str(exc)[:200]}")
            log.warning("startup migrations failed (attempt %s): %s", attempt + 1, exc)
            time.sleep(10 * (attempt + 1))
    try:
        from backend.analysis import lineage
        t0 = time.time()
        lineage.graph()
        STARTUP["warm"] = f"lineage graph warmed in {time.time() - t0:.1f}s"
    except Exception as exc:  # noqa: BLE001
        STARTUP["errors"].append(f"warm-up: {type(exc).__name__}: {str(exc)[:200]}")


def _sla_loop() -> None:
    from backend import notifications

    while True:
        time.sleep(900)
        try:
            notifications.evaluate_sla()
        except Exception as exc:  # noqa: BLE001
            log.warning("SLA evaluation failed: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    threading.Thread(target=_startup_work, name="startup", daemon=True).start()
    threading.Thread(target=_sla_loop, name="sla", daemon=True).start()
    yield
    from backend.core import lakebase
    lakebase.close()


app = FastAPI(title="Stryker UC07 pipeline agent", version="1.0.0", lifespan=lifespan)


@app.exception_handler(AppError)
async def app_error(request: Request, exc: AppError):
    if request.method == "GET" and exc.status >= 500:
        return JSONResponse(envelope(None, "synthetic", exc.detail), status_code=200)
    return JSONResponse({"detail": exc.detail, "code": exc.code, **exc.extra}, status_code=exc.status)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    if request.method == "GET":     # reads never 500: degrade to an explicit empty envelope
        return JSONResponse(envelope(None, "synthetic", f"{type(exc).__name__}: {str(exc)[:200]}"), status_code=200)
    return JSONResponse({"detail": f"{type(exc).__name__}: {str(exc)[:300]}", "code": "internal"}, status_code=500)


app.include_router(api.router)


@app.get("/api/startup")
def startup_state():
    return STARTUP


if (STATIC_DIR / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")


@app.get("/{full_path:path}")
def spa(full_path: str):
    if full_path.startswith("api/"):
        return JSONResponse({"detail": "not found", "code": "not_found"}, status_code=404)
    candidate = (STATIC_DIR / full_path).resolve()
    if full_path and candidate.is_file() and STATIC_DIR.resolve() in candidate.parents:
        return FileResponse(candidate)
    index = STATIC_DIR / "index.html"
    if index.is_file():
        return FileResponse(index)
    return JSONResponse({"detail": "UI not built: run the frontend build"}, status_code=503)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("DATABRICKS_APP_PORT", "8000")), log_level="info")
