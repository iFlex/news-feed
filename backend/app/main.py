import logging
import mimetypes
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import auth
from app.api import api_router
from app.config import settings
from app.db import SessionLocal, init_db
from app.ingestion.scheduler import FetchScheduler
from app import dedup
from app.alerts import get_setting, set_setting
from app.ranking import backfill_unscored
from app.seed import seed_if_empty

# Windows can map .js to text/plain via the registry, which breaks the service worker.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("application/manifest+json", ".webmanifest")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("newsfeed")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    init_db()
    auth.load_config()
    if settings.seed_on_empty and seed_if_empty():
        log.info("database seeded from seed.yaml")
    with SessionLocal() as db:  # rank articles stored before ranking existed
        if scored := backfill_unscored(db):
            db.commit()
            log.info("ranked %d existing articles", scored)
    with SessionLocal() as db:  # merge duplicate stories among articles stored before merging existed
        dedup.repair_orphans(db)
        if get_setting(db, "dedup_version") != dedup.DEDUP_VERSION:
            merged = dedup.remerge_all(db)
            set_setting(db, "dedup_version", dedup.DEDUP_VERSION)
            if merged:
                dedup.sync_read_state(db)
                log.info("merged %d duplicate articles into existing stories", merged)
        db.commit()
    scheduler = FetchScheduler(settings.scheduler_tick_seconds, settings.fetch_workers)
    app.state.scheduler = scheduler
    if settings.scheduler_enabled:
        scheduler.start()
    try:
        yield
    finally:
        scheduler.stop()


app = FastAPI(title="Newsfeed", version="0.1.0", lifespan=lifespan)

# API routes that work without logging in. The web app itself (HTML/JS/CSS) is public and shows a
# login screen; everything with your data sits behind /api and needs a session.
PUBLIC_API = {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/logout"}


@app.middleware("http")
async def require_login(request: Request, call_next):  # type: ignore[no-untyped-def]
    path = request.url.path
    if (path.startswith("/api/") or path in ("/docs", "/openapi.json", "/redoc")) and path not in PUBLIC_API:
        if auth.load_config().enabled and not auth.session_valid(request.cookies.get(auth.COOKIE_NAME)):
            return JSONResponse({"detail": "Not logged in"}, status_code=401)
    return await call_next(request)


app.include_router(api_router)


# Serve the built frontend (production / Docker). In development, Vite serves it and proxies /api.
_static = settings.static_dir.resolve() if settings.static_dir else None
if _static and (_static / "index.html").is_file():
    if (_static / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=_static / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str) -> FileResponse:
        if full_path.startswith("api/"):
            raise HTTPException(404)
        candidate = (_static / full_path).resolve()
        if full_path and candidate.is_file() and _static in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(_static / "index.html")
