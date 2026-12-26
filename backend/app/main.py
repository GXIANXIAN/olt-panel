from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.crypto import ensure_secret_key
from app.core.database import dispose_engine
from app.services.bootstrap import seed_default_device
from app.services.onu_writes import recover_interrupted_operations
from app.services.polling import PollerWorker
from app.services.scheduler import SchedulerWorker

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("app.main")

settings = get_settings()
_docs_enabled = settings.environment != "production"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_directories()
    ensure_secret_key()
    seed_default_device()
    try:
        recover_interrupted_operations()
    except Exception:  # noqa: BLE001 - recovery must not block startup
        logger.exception("ONU write operation recovery failed")
    worker = PollerWorker(settings)
    scheduler = SchedulerWorker(settings)
    app.state.poller = worker
    app.state.scheduler = scheduler
    if settings.polling_enabled:
        await worker.start()
        if settings.scheduler_enabled:
            await scheduler.start()
    logger.info(
        "application started mode=%s polling=%s data_dir=%s",
        settings.mode,
        settings.polling_enabled,
        settings.resolved_data_dir,
    )
    try:
        yield
    finally:
        await scheduler.stop()
        await worker.stop()
        dispose_engine()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    docs_url="/api/docs" if _docs_enabled else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if _docs_enabled else None,
    lifespan=lifespan,
)

app.include_router(api_router)


_ERROR_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "validation_error",
    429: "too_many_requests",
    500: "server_error",
}


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(_request: Request, exc: StarletteHTTPException):
    message = exc.detail if isinstance(exc.detail, str) else "请求失败"
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "code": _ERROR_CODES.get(exc.status_code, "http_error"),
            "message": message,
        },
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request: Request, exc: RequestValidationError):
    detail = []
    for error in exc.errors():
        loc = ".".join(str(part) for part in error.get("loc", ()))
        detail.append({"loc": loc, "msg": error.get("msg", "invalid"), "type": error.get("type")})
    return JSONResponse(
        status_code=422,
        content={
            "code": "validation_error",
            "message": "请求参数校验失败",
            "detail": detail,
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"code": "server_error", "message": "服务器内部错误，请稍后再试"},
    )


_CSP = (
    "default-src 'self'; img-src 'self' data:; "
    "style-src 'self' 'unsafe-inline'; script-src 'self'; "
    "connect-src 'self'; font-src 'self' data:; object-src 'none'; "
    "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    path = request.url.path
    if path.startswith("/api/") and not path.startswith("/api/docs") and path != "/api/openapi.json":
        response.headers.setdefault("Cache-Control", "no-store")
    if not path.startswith("/api/docs") and path != "/api/openapi.json":
        response.headers.setdefault("Content-Security-Policy", _CSP)
    return response


def _register_frontend() -> None:
    """Serve the built Vue SPA in production (or locally after `pnpm build`)."""
    dist = settings.frontend_dist_dir
    index = dist / "index.html"
    if not index.is_file():
        logger.info("frontend dist not found at %s; API-only mode", dist)
        return
    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="frontend-assets")
    root = dist.resolve()

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str):
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="接口不存在")
        candidate = (root / full_path).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            raise HTTPException(status_code=404, detail="资源不存在") from None
        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index)


_register_frontend()
