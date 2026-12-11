import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import router
from app.config.settings import settings
from app.security.api_auth import api_token_status
from app.security.conversation import SESSION_TOKEN_HEADER

from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    import logging
    logger = logging.getLogger("jarvis.startup")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        ch = logging.StreamHandler()
        ch.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
        logger.addHandler(ch)

    logger.info("STAGE 1: settings.validate()")
    settings.validate()
    
    logger.info("STAGE 2: optional catalogue discovery and separately approved qualification")


    logger.info("STAGE 3: capability registry initialization")
    try:
        from app.capabilities.builtin import register_builtins
        register_builtins()
    except Exception as e:
        logger.warning(f"Capability registration failed: {e}")

    logger.info("STAGE 4: research initialization")
    try:
        from app.research.provider import research_manager
        from app.research.duckduckgo import DuckDuckGoProvider
        research_manager.set_provider(DuckDuckGoProvider())
    except Exception as e:
        logger.warning(f"Research init failed: {e}")

    logger.info("STAGE 5: MCP autoconnect check")
    mcp_autoconnect = os.getenv("JARVIS_MCP_AUTOCONNECT") == "1"
    if mcp_autoconnect:
        try:
            from app.mcp.config import autoconnect
            autoconnect()
        except Exception as exc:
            logger.warning("MCP autoconnect failed: %s", type(exc).__name__)

    logger.info("STAGE 5.6: Wake session manager initialization")
    try:
        from app.wake.session import wake_session_registry
        wake_session_registry.reset_all()
        logger.info(
            "Wake greeting: enabled=%s, cooldown=%ds, session_timeout=%ds",
            settings.GREETING_ENABLED,
            settings.GREETING_COOLDOWN_SECONDS,
            settings.SESSION_TIMEOUT_SECONDS,
        )
    except Exception as e:
        logger.warning(f"Wake session manager initialization failed: {e}")

    logger.info("STAGE 6: mission receipts")
    try:
        from app.mission.store import mission_store
        interrupted = mission_store.record_interruptions()
        if interrupted:
            logger.info("Marked %d mission receipt(s) interrupted; no work replayed", interrupted)
    except OSError as exc:
        logger.warning("Mission receipt reconciliation failed (%s)", type(exc).__name__)
        
    logger.info("STAGE 7: application startup complete")
    
    import asyncio
    from contextlib import suppress

    catalogue_task = None
    qualification_task = None
    if settings.NVIDIA_DISCOVERY_ENABLED:
        from app.config.settings import BASE_DIR
        from app.llm.provider import refresh_nvidia_catalogue
        from app.providers.registry import provider_registry

        async def maintain_catalogue() -> None:
            try:
                await asyncio.to_thread(provider_registry.open_catalogue, BASE_DIR / "data" / "catalogue-v1" / "nvidia.json")
            except (OSError, ValueError) as exc:
                logger.warning("Cannot load private catalogue (%s)", type(exc).__name__)
                return
            while True:
                await asyncio.to_thread(refresh_nvidia_catalogue)
                await asyncio.sleep(settings.NVIDIA_REFRESH_INTERVAL_SECONDS)

        catalogue_task = asyncio.create_task(maintain_catalogue())
        if os.getenv('JARVIS_NVIDIA_STANDING_QUALIFICATION') == '1':
            from pathlib import Path
            from threading import Event
            from app.providers.qualification_operator import run_operator_tick

            qualification_stop = Event()
            qualification_root = Path.home() / '.local' / 'state' / 'jarvis' / 'nvidia-qualification-v1'

            async def qualify_catalogue() -> None:
                while not qualification_stop.is_set():
                    try:
                        await asyncio.to_thread(run_operator_tick, qualification_root,
                                                provider_registry, qualification_stop)
                    except (OSError, ValueError) as exc:
                        logger.warning('NVIDIA standing qualification stopped (%s)', type(exc).__name__)
                        return
                    await asyncio.sleep(15)

            qualification_task = asyncio.create_task(qualify_catalogue())
    try:
        yield
    finally:
        if qualification_task is not None:
            qualification_stop.set()
            qualification_task.cancel()
            with suppress(asyncio.CancelledError):
                await qualification_task
        if catalogue_task is not None:
            catalogue_task.cancel()
            with suppress(asyncio.CancelledError):
                await catalogue_task
        from app.browser.driver import browser_manager

        try:
            await asyncio.to_thread(browser_manager.shutdown)
        except Exception as exc:
            logger.warning('Owned browser shutdown failed (%s)', type(exc).__name__)

    logger.info("STAGE 1: Shutting down JARVIS...")
    try:
        from app.mcp.manager import mcp_manager
        await mcp_manager.disconnect_all()
        logger.info("MCP connections closed.")
    except Exception as e:
        logger.warning(f"Failed to cleanly disconnect MCP: {e}")


app = FastAPI(
    title="JARVIS Backend",
    version="0.1.0",
    lifespan=lifespan,
)

@app.middleware("http")
async def require_api_token(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and not (path == "/api/system/health" and request.method == "GET"):
        status = api_token_status(request.headers)
        if status == 503:
            return JSONResponse(status_code=503, content={"detail": "API authentication is not configured"})
        if status == 401:
            return JSONResponse(status_code=401, content={"detail": "Unauthorized"},
                                headers={"WWW-Authenticate": "Bearer"})
    return await call_next(request)


# CORS handles preflight outside authentication; all private requests still need a token.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["null"],  # Packaged Electron uses file://.
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[SESSION_TOKEN_HEADER],
)

app.include_router(router)


@app.get("/")
def root():
    return {
        "message": "JARVIS Backend Running",
    }
