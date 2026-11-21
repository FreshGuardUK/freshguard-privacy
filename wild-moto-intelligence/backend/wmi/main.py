"""FastAPI application factory.

Security posture for a local-only MVP:

* binds to 127.0.0.1 by default (see config);
* rejects requests whose Host header is not local (defends against DNS
  rebinding attacks from malicious websites);
* rejects state-changing requests from a foreign Origin (defends against
  cross-site request forgery from pages open in the same browser);
* serves the built dashboard and the JSON API from one origin; no CORS.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from wmi import __version__
from wmi.config import get_settings
from wmi.logging_setup import configure_logging

log = logging.getLogger(__name__)

LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1", "testserver"}


class LocalOnlyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        settings = get_settings()
        allowed = set(LOCAL_HOSTS)
        if settings.host not in ("127.0.0.1", "localhost", "0.0.0.0"):
            allowed.add(settings.host)
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].lower()
        if host and host not in allowed:
            return JSONResponse({"detail": "Host not allowed"}, status_code=403)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if origin and origin != "null":
                ohost = (urlsplit(origin).hostname or "").lower()
                if ohost not in allowed:
                    return JSONResponse({"detail": "Cross-origin request refused"}, status_code=403)
        return await call_next(request)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from wmi import db
    from wmi.monitor.scanner import mark_interrupted_scans
    from wmi.monitor.scheduler import MonitorScheduler, ScanExecutor
    from wmi.seed import seed_database

    settings = get_settings()
    settings.ensure_dirs()
    configure_logging(settings.logs_dir)
    db.init_engine(settings)
    db.run_migrations()
    with db.session_scope() as s:
        seed_database(s)
    interrupted = mark_interrupted_scans()
    if interrupted:
        log.warning("Marked %s interrupted scan(s) from a previous run", interrupted)
    executor = ScanExecutor(settings.scan_workers)
    scheduler = MonitorScheduler(executor)
    if settings.scheduler_enabled:
        scheduler.start()
    app.state.executor = executor
    app.state.scheduler = scheduler
    log.info("Wild Moto Intelligence %s ready on http://%s:%s", __version__, settings.host, settings.port)
    try:
        yield
    finally:
        scheduler.shutdown()
        executor.shutdown()


def create_app() -> FastAPI:
    from wmi.api import admin, catalogue, findings, monitoring

    app = FastAPI(title="Wild Moto Intelligence", version=__version__, lifespan=lifespan,
                  docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    app.add_middleware(LocalOnlyMiddleware)
    for module in (monitoring, findings, catalogue, admin):
        app.include_router(module.router, prefix="/api")

    dist: Path = get_settings().frontend_dist
    if (dist / "index.html").exists():
        if (dist / "assets").exists():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse({"detail": "Not found"}, status_code=404)
            candidate = (dist / full_path).resolve()
            if full_path and candidate.is_file() and dist.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")
    else:
        @app.get("/", include_in_schema=False)
        async def no_frontend():
            return JSONResponse({
                "message": "API is running, but the dashboard has not been built. "
                           "Run scripts\\install.ps1 (Windows) or 'npm run build' in frontend/.",
                "api_docs": "/api/docs",
            })
    return app


app = create_app()
