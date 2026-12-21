"""FastAPI application construction and ASGI entry point."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from redis import asyncio as redis_async
from starlette.middleware.trustedhost import TrustedHostMiddleware

from mi_api.config import APISettings, Environment
from mi_api.dependencies import DatabaseManager
from mi_api.errors import register_exception_handlers
from mi_api.exception_handlers import market_data_error_handler
from mi_api.middleware import RequestContextMiddleware
from mi_api.observability import configure_logging, get_logger
from mi_api.observability.fmp_rate_log import DailyJsonlFile, FmpRateLogWriter
from mi_api.routers import build_api_router, health_router
from mi_sdk.cache import CacheSwitch, RedisCache, ResponseCache, WeekdayCalendar, XNYSCalendar
from mi_sdk.interfaces.cache import MarketCalendar
from mi_sdk.metrics import get_fmp_meter
from mi_sdk.services.exceptions import MarketDataError


def _market_calendar(logger: Any) -> MarketCalendar:
    # The cache must never stop the API from starting: fall back to weekdays only.
    try:
        return XNYSCalendar()
    except Exception:
        logger.warning("market_calendar_unavailable", fallback="weekdays", exc_info=True)
        return WeekdayCalendar()


def _start_fmp_rate_log(settings: APISettings, logger: Any) -> Any:
    """Start the per-interval FMP rate log task; None when disabled or the file is unusable."""
    if not settings.fmp_rate_log_enabled:
        return None
    rate_file = DailyJsonlFile(
        settings.fmp_rate_log_dir, retention_days=settings.fmp_rate_log_retention_days
    )
    if not rate_file.open_check():
        return None
    meter = get_fmp_meter()
    meter.snapshot_and_reset()  # drop anything counted before startup
    writer = FmpRateLogWriter(
        meter,
        rate_file,
        settings.fmp_rate_log_interval_sec,
        settings.fmp_rate_limit_per_min,
    )
    task = asyncio.create_task(writer.run(), name="fmp_rate_log")
    logger.info(
        "fmp_rate_log_started",
        dir=settings.fmp_rate_log_dir,
        retention_days=settings.fmp_rate_log_retention_days,
        interval_sec=settings.fmp_rate_log_interval_sec,
    )
    return task, writer


async def _stop_fmp_rate_log(started: Any) -> None:
    if started is None:
        return
    task, writer = started
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    writer.close()  # flushes the partial last window


def _lifespan(settings: APISettings) -> Any:
    # Run once around the application's lifetime: create shared database and Redis
    # resources before requests are served, then close them during shutdown.
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        logger = get_logger(__name__)
        app.state.database = (
            DatabaseManager(settings.database_url) if settings.database_url else None
        )
        app.state.redis = (
            redis_async.Redis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_timeout=0.5,
                socket_connect_timeout=0.5,
            )
            if settings.redis_url
            else None
        )
        # One Redis connection shared by the cache; the switch lives on app.state.
        app.state.response_cache = (
            ResponseCache(
                RedisCache(app.state.redis, app.state.cache_switch), _market_calendar(logger)
            )
            if app.state.redis is not None
            else None
        )
        fmp_rate_log = _start_fmp_rate_log(settings, logger)
        app.state.fmp_rate_task = fmp_rate_log[0] if fmp_rate_log else None
        logger.info("application_started", environment=settings.app_env.value)
        try:
            yield
        finally:
            await _stop_fmp_rate_log(fmp_rate_log)
            if app.state.redis is not None:
                await app.state.redis.close()
            if app.state.database is not None:
                app.state.database.dispose()
            logger.info("application_stopped")

    return lifespan


def create_app(settings: APISettings | None = None) -> FastAPI:
    """Construct and configure an isolated FastAPI application."""

    resolved_settings = settings or APISettings()
    configure_logging(
        resolved_settings.log_level,
        json_logs=resolved_settings.app_env is Environment.PRODUCTION,
    )
    docs_url = "/docs" if resolved_settings.enable_docs else None
    openapi_url = "/openapi.json" if resolved_settings.enable_docs else None

    application = FastAPI(
        title=resolved_settings.app_name,
        description="Market Insights HTTP API",
        version=resolved_settings.app_version,
        debug=resolved_settings.debug,
        docs_url=docs_url,
        redoc_url=None,
        openapi_url=openapi_url,
        lifespan=_lifespan(resolved_settings),
    )
    application.state.settings = resolved_settings
    application.state.database = None
    application.state.redis = None
    application.state.response_cache = None
    application.state.fmp_rate_task = None
    application.state.cache_switch = CacheSwitch(resolved_settings.cache_enabled)

    application.include_router(health_router)
    application.include_router(build_api_router(), prefix=resolved_settings.api_v1_prefix)
    register_exception_handlers(application)
    application.add_exception_handler(MarketDataError, market_data_error_handler)

    application.add_middleware(GZipMiddleware, minimum_size=1000)
    if resolved_settings.cors_allowed_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=resolved_settings.cors_allowed_origins,
            allow_credentials="*" not in resolved_settings.cors_allowed_origins,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        )
    application.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=resolved_settings.trusted_hosts,
    )
    application.add_middleware(RequestContextMiddleware)
    return application


app = create_app()
