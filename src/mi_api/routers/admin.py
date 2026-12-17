"""Admin operations, protected by the X-Admin-Key header.

GET /api/v1/admin/cache   current cache state
PUT /api/v1/admin/cache   {"enabled": false} before Redis maintenance, true after

The switch is in memory and per process; a restart resets it to CACHE_ENABLED.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from mi_api.config import APISettings
from mi_api.dependencies.cache import get_cache_switch
from mi_api.dependencies.settings import get_settings
from mi_api.observability import get_logger
from mi_api.schemas.admin import CacheStatusResponse, CacheToggleRequest
from mi_api.schemas.errors import ErrorEnvelope
from mi_api.security.admin import require_admin
from mi_sdk.cache import CacheSwitch

logger = get_logger(__name__)

router = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
    responses={
        401: {"model": ErrorEnvelope, "description": "Missing or invalid X-Admin-Key"},
        503: {"model": ErrorEnvelope, "description": "Admin endpoints not configured"},
    },
)


def _status(switch: CacheSwitch, settings: APISettings) -> CacheStatusResponse:
    return CacheStatusResponse(enabled=switch.enabled, redisConfigured=bool(settings.redis_url))


@router.get("/cache", response_model=CacheStatusResponse, summary="Get response cache state")
async def get_cache_state(
    switch: Annotated[CacheSwitch, Depends(get_cache_switch)],
    settings: Annotated[APISettings, Depends(get_settings)],
) -> CacheStatusResponse:
    return _status(switch, settings)


@router.put("/cache", response_model=CacheStatusResponse, summary="Turn the response cache on/off")
async def set_cache_state(
    body: CacheToggleRequest,
    request: Request,
    switch: Annotated[CacheSwitch, Depends(get_cache_switch)],
    settings: Annotated[APISettings, Depends(get_settings)],
) -> CacheStatusResponse:
    previous = switch.enabled
    switch.set(body.enabled)
    logger.info(
        "cache_switch_changed",
        previous=previous,
        enabled=body.enabled,
        request_id=getattr(request.state, "request_id", None),
    )
    return _status(switch, settings)
