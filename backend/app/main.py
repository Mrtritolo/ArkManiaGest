"""
ArkManiaGest — FastAPI backend entry point.

Configuration architecture:
  - DB credentials, JWT secret, encryption key  → .env file
  - Users, SSH machines, app settings           → database (arkmaniagest_* tables)
  - The backend starts directly with no manual unlock step.
"""
import os
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import APP_VERSION, server_settings

IS_PRODUCTION = not server_settings.DEBUG
log = logging.getLogger("arkmaniagest")

# Threads behind asyncio.to_thread: SSH sessions, sync DB reads, bcrypt.
# asyncio's default is min(32, CPUs + 4), six on a 2-vCPU host, so a few
# long host actions queued login and every other blocking call behind them.
# The threads mostly wait on the network, and each store read opens its own
# DB connection, well inside MariaDB's default max_connections (151).
_WORKER_THREADS = 64

# Surfaced via /health so operators can spot a botched schema migration
# without grepping journalctl.  The lifespan handler intentionally swallows
# create_app_tables / create_marketplace_tables failures (so /health keeps
# answering and the UI is reachable), which used to make the failure mode
# invisible until the first request hit a missing column.  /health is
# public, so only the component and exception class are kept here; the
# message (DB host, user, SQL) goes to the log only.
_SCHEMA_INIT_ERRORS: list[str] = []


# =============================================
#  Lifespan (startup / shutdown)
# =============================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan handler.

    Startup sequence:
      1. Generate missing secrets and persist them to .env
      2. Initialise AES-256-GCM field encryption
      3. Connect to the database and create missing application tables

    Shutdown:
      - Dispose the async SQLAlchemy engine
    """
    # --- Startup ---
    import asyncio as _asyncio
    from concurrent.futures import ThreadPoolExecutor
    _asyncio.get_running_loop().set_default_executor(
        ThreadPoolExecutor(max_workers=_WORKER_THREADS, thread_name_prefix="arkm-worker")
    )

    # 1. Generate JWT_SECRET / FIELD_ENCRYPTION_KEY if not present in .env
    server_settings.ensure_secrets()

    # 2. Initialise field encryption
    from app.core.encryption import init_encryption
    init_encryption(server_settings.FIELD_ENCRYPTION_KEY)
    log.info("AES-256-GCM field encryption initialised")

    # 3. Initialise the async DB engines (panel + plugin)
    from app.db.session import (
        init_engine, init_plugin_engine, create_app_tables,
        create_marketplace_tables,
    )
    if server_settings.DB_PASSWORD:
        init_engine(server_settings.database_url, debug=server_settings.DEBUG)
        log.info(
            "Panel DB connected: %s:%s/%s",
            server_settings.DB_HOST,
            server_settings.DB_PORT,
            server_settings.DB_NAME,
        )

        # 4. Create panel tables if they do not exist yet.  If the host
        # is unreachable / credentials are wrong, log a warning and let
        # the app come up so /health still answers and the operator can
        # investigate from the UI instead of staring at a dead service.
        try:
            await create_app_tables()
            log.info("arkmaniagest_* panel tables verified / created")
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "Panel DB schema init failed (continuing in limited mode): %s",
                exc,
            )
            _SCHEMA_INIT_ERRORS.append(f"panel: {type(exc).__name__}")

        # 4b. Actions a previous process never finished (restart mid-update).
        #     Bounded: with the DB unreachable, a third unbounded connect
        #     attempt pushed boot past the 5-minute health cron.
        from app.core.store import fail_interrupted_actions_async
        from app.db import session as db_session

        async def _close_interrupted() -> tuple[int, int]:
            async with db_session._async_session() as session:
                counts = await fail_interrupted_actions_async(session)
                await session.commit()
                return counts

        try:
            closed, reset = await _asyncio.wait_for(_close_interrupted(), 15)
            if closed or reset:
                log.warning(
                    "Closed %s interrupted instance action(s), %s instance(s) set to error",
                    closed, reset,
                )
        except Exception as exc:  # noqa: BLE001
            log.warning("Closing interrupted instance actions failed: %s", exc)

        # 5. Initialise the plugin DB engine (falls back to panel DSN when
        #    no PLUGIN_DB_* variables are configured in .env)
        init_plugin_engine(
            server_settings.plugin_database_url,
            debug=server_settings.DEBUG,
        )
        if server_settings.plugin_db_is_separate:
            log.info(
                "Plugin DB connected: %s:%s/%s",
                server_settings.plugin_db_host,
                server_settings.plugin_db_port,
                server_settings.plugin_db_name,
            )
        else:
            log.info("Plugin DB: shared with panel DB (no PLUGIN_DB_* configured)")

        # 5b. Create the marketplace tables in the plugin DB if missing.
        # See docs/MARKETPLACE_API_CONTRACT.md -- panel-owned at boot,
        # written by both plugin and panel at runtime.
        try:
            await create_marketplace_tables()
            log.info("ARKM_market_* marketplace tables verified / created")
        except Exception as exc:  # noqa: BLE001
            log.warning("Marketplace table init failed (non-fatal): %s", exc)
            _SCHEMA_INIT_ERRORS.append(f"marketplace: {type(exc).__name__}")
    else:
        log.warning(
            "DB_PASSWORD not set in .env — backend running in limited mode"
        )

    # 6. GDPR retention job: purge expired audit/action rows daily.
    from app.services.retention import retention_loop
    retention_task = _asyncio.create_task(retention_loop())

    # 7. Memory watchdog for native-Windows instances.  Always started: it
    #    logs threshold breaches even when NATIVE_WATCHDOG_ENABLED is off,
    #    and no-ops entirely on installs with no native machines.
    from app.services.native_watchdog import watchdog_loop
    watchdog_task = _asyncio.create_task(watchdog_loop())

    # 8. Instance status refresh: keeps the status column in step with the
    #    hosts when a server starts or stops outside the panel.
    from app.services.status_poller import status_poll_loop
    status_poll_task = _asyncio.create_task(status_poll_loop())

    yield

    # --- Shutdown ---
    status_poll_task.cancel()
    watchdog_task.cancel()
    retention_task.cancel()
    from app.db.session import close_engine, close_plugin_engine
    await close_plugin_engine()
    await close_engine()
    log.info("Database connections closed")


app = FastAPI(
    title="ArkManiaGest",
    version=APP_VERSION,
    description="Comprehensive manager for ARK: Survival Ascended servers",
    # Docs endpoints are disabled in production
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
    redirect_slashes=False,
    lifespan=lifespan,
)


# =============================================
#  Security middleware (registered before CORS)
# =============================================
from app.core.security import (
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
    RequestSizeLimitMiddleware,
)

# Append security headers to every response
app.add_middleware(SecurityHeadersMiddleware)

# Rate limiting: relaxed in debug mode, stricter in production
app.add_middleware(
    RateLimitMiddleware,
    general_limit=200 if server_settings.DEBUG else 120,
    auth_limit=20 if server_settings.DEBUG else 10,
)

# Reject request bodies larger than 10 MB
app.add_middleware(RequestSizeLimitMiddleware, max_size=10 * 1024 * 1024)

# Optional IP allowlist (comma-separated in ALLOWED_IPS env var)
if server_settings.ALLOWED_IPS:
    from app.core.security import IPWhitelistMiddleware
    allowed = {ip.strip() for ip in server_settings.ALLOWED_IPS.split(',') if ip.strip()}
    if allowed:
        app.add_middleware(IPWhitelistMiddleware, allowed_ips=allowed)

# =============================================
#  CORS
# =============================================
app.add_middleware(
    CORSMiddleware,
    allow_origins=server_settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    allow_headers=["Content-Type", "Authorization"],
    expose_headers=["X-RateLimit-Limit", "X-RateLimit-Remaining"],
)


# =============================================
#  Health check
# =============================================
@app.get("/health", tags=["System"])
async def health_check():
    """Return basic liveness/readiness information."""
    from app.db import session as db_session
    return {
        "status": "ok",
        "app": "ArkManiaGest",
        "version": APP_VERSION,
        "db_ready": db_session._async_session is not None,
        "plugin_db_ready": db_session._plugin_async_session is not None,
        "schema_init_errors": list(_SCHEMA_INIT_ERRORS),
        "pid": os.getpid(),
    }


# =============================================
#  Global exception handler
# =============================================
#
# Default FastAPI behaviour for any uncaught exception is to log
# `Exception in ASGI application` to stderr and reply with
# `Internal Server Error` (no JSON body, no detail).  That gives
# the frontend nothing to display and us nothing to debug, which is
# exactly what bit the v2.3.8 -> v2.3.9 self-update flow ("Request
# failed with status code 500" + an empty backend-error.log).
#
# This handler:
#   * always returns a proper JSON `{detail: ...}` body so the UI's
#     existing axios interceptor + error handlers show a real message,
#   * logs the full traceback at ERROR level (which systemd routes to
#     /var/log/arkmaniagest/backend-error.log via StandardError=append),
#   * includes the exception class name so a single-line UI toast
#     stays useful ("AttributeError: 'NoneType' object has no ...").
import logging as _logging
import uuid as _uuid
from fastapi import Request as _Request
from fastapi.responses import JSONResponse as _JSONResponse
from starlette.exceptions import HTTPException as _StarletteHTTPException

_log = _logging.getLogger("arkmaniagest.exceptions")


@app.exception_handler(Exception)
async def _global_exception_handler(request: _Request, exc: Exception):
    # FastAPI/Starlette HTTPExceptions carry a deliberate status code +
    # detail body and must reach the default handler unchanged -- if we
    # caught them here we'd turn legitimate 401/403/404/409s into 500s
    # and clobber the structured `detail` payload route handlers rely on.
    if isinstance(exc, _StarletteHTTPException):
        raise exc

    error_id = _uuid.uuid4().hex[:12]
    _log.exception(
        "Unhandled exception [%s] during %s %s: %s",
        error_id, request.method, request.url.path, exc,
    )

    # In production, never echo the exception class or message to the
    # client -- SQLAlchemy / paramiko / OS errors leak table names,
    # hostnames, key paths and absolute filesystem paths.  Surface a
    # correlation id instead so the operator can grep the log.
    if server_settings.DEBUG:
        body = {
            "detail":   f"{type(exc).__name__}: {exc}",
            "path":     request.url.path,
            "error_id": error_id,
        }
    else:
        body = {
            "detail":   "Internal server error.",
            "error_id": error_id,
        }
    return _JSONResponse(status_code=500, content=body)


# =============================================
#  API routes
# =============================================
from app.api.routes import router as api_router
app.include_router(api_router, prefix="/api/v1")
