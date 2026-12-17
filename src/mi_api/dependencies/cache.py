"""Response cache dependency."""

from typing import cast

from fastapi import Request

from mi_sdk.cache import CacheSwitch, ResponseCache


def get_response_cache(request: Request) -> ResponseCache | None:
    """The shared cache built in the lifespan; None when Redis is not configured."""
    response_cache: ResponseCache | None = getattr(request.app.state, "response_cache", None)
    return response_cache


def get_cache_switch(request: Request) -> CacheSwitch:
    """The process-local cache on/off switch created with the application."""
    return cast(CacheSwitch, request.app.state.cache_switch)
