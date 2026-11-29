"""Entry point / Facade.

By default one process hosts all three organisations under separate URL
prefixes (/gov, /eptc, /ers), each with its own database and its own API, and
they still talk to each other through signed HTTP calls. That keeps free
cloud hosting simple. Set RCS_ORGS=GOV (or EPTC / ERS) to run a single
organisation on its own server, and point GOV_URL / EPTC_URL / ERS_URL at the
others: see docker-compose.yml.
"""
from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .common.config import APP_VERSION, get_settings
from .common.peer import set_inprocess_app

ORGS = [o.strip().upper() for o in os.environ.get("RCS_ORGS", "GOV,EPTC,ERS").split(",") if o.strip()]
WEB = Path(__file__).resolve().parents[1] / "web"

modules = {}
if "GOV" in ORGS:
    from .government import api as gov
    modules["GOV"] = ("/gov", gov)
if "EPTC" in ORGS:
    from .eptc import api as eptc
    modules["EPTC"] = ("/eptc", eptc)
if "ERS" in ORGS:
    from .ers import api as ers
    modules["ERS"] = ("/ers", ers)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    tasks = [asyncio.create_task(m.ctx.broker.run_forever()) for _, m in modules.values()]
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(
    title="Integrated Government Revenue Collection System (Government - EPTC - ERS)",
    version=APP_VERSION,
    description="CSC411 Mini Project. Each organisation's API has its own Swagger page: /gov/docs, /eptc/docs, /ers/docs.",
    lifespan=lifespan,
)

for prefix, m in modules.values():
    app.mount(prefix, m.app)


@app.get("/health", tags=["system"])
async def health():
    s = get_settings()
    return {
        "status": "UP",
        "version": APP_VERSION,
        "organisations": {k: {"prefix": p, "outbox_pending": m.db.one("SELECT COUNT(*) n FROM outbox WHERE status='PENDING'")["n"]}
                          for k, (p, m) in modules.items()},
        "peer_mode": s.peer_mode,
    }


if WEB.exists() and len(modules) == 3:
    app.mount("/static", StaticFiles(directory=str(WEB)), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(WEB / "index.html")
else:
    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse(next(iter(modules.values()))[0] + "/docs")

set_inprocess_app(app)
