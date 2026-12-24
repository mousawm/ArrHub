from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import get_settings
from .db import init_db
from .redact import MaskingFormatter
from .routers import (alerts, apps, arr_settings, auth, backup, brain, connect, crossapp, discover, home, integrations, lists, notifications, stats, system,
                      trash, updates)
from .services.alerts import run_alerts
from .services.brain.engine import engine as brain_engine
from .services.poller import poller
from .services.trash.runs import runner as trash_runner
from .services.watching import watching
from .services.updates import finish_pending, scheduler as update_scheduler

settings = get_settings()
_log_handler = logging.StreamHandler()
_log_handler.setFormatter(MaskingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
logging.basicConfig(level=settings.log_level.upper(), handlers=[_log_handler])
logging.getLogger("httpx").setLevel(logging.WARNING)  # never log request URLs (SABnzbd keys live in query)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if run_alerts not in poller.on_cycle:
        poller.on_cycle.append(run_alerts)
    if watching.on_cycle not in poller.on_cycle:
        poller.on_cycle.append(watching.on_cycle)
    poller.start()
    trash_runner.start_scheduler()
    finish_pending()
    update_scheduler.start()
    brain_engine.start()
    yield
    await brain_engine.stop()
    await watching.stop()
    await update_scheduler.stop()
    await trash_runner.stop()
    await poller.stop()


def create_app(start_background: bool = True) -> FastAPI:
    app = FastAPI(title="ArrHub", version=system.VERSION, lifespan=lifespan if start_background else None,
                  docs_url=None, redoc_url=None, openapi_url="/api/openapi.json")

    @app.middleware("http")
    async def csrf_and_headers(request: Request, call_next):
        # CSRF defence in depth (cookies are SameSite=Strict): state-changing API calls must come
        # from our own JS, which always sends this header. Browsers can't add it cross-site without CORS.
        if request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get("x-requested-with") != "ArrHub":
                return JSONResponse({"detail": "Missing X-Requested-With header"}, status_code=403)
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    app.include_router(system.router)
    app.include_router(auth.router)
    app.include_router(integrations.router)
    app.include_router(home.router)
    app.include_router(alerts.router)
    app.include_router(notifications.router)
    app.include_router(arr_settings.router)
    app.include_router(apps.router)
    app.include_router(crossapp.router)
    app.include_router(trash.router)
    app.include_router(updates.router)
    app.include_router(backup.router)
    app.include_router(discover.router)
    app.include_router(lists.router)
    app.include_router(brain.router)
    app.include_router(connect.router)
    app.include_router(stats.router)

    static = settings.static_dir
    if (static / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse({"detail": "Not found"}, status_code=404)
            candidate = (static / full_path).resolve()
            if full_path and candidate.is_file() and static.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(static / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
