"""Dependency providers for sector services."""

from typing import Annotated

from fastapi import Depends

from mi_api.dependencies.cache import get_response_cache
from mi_sdk.cache import ResponseCache
from mi_sdk.config.settings import SDKSettings
from mi_sdk.factory import ServiceFactory
from mi_sdk.services.sector_leadership_service import SectorLeadershipService
from mi_sdk.services.sector_summary_service import SectorSummaryService


def get_sector_summary_service(
    cache: Annotated[ResponseCache | None, Depends(get_response_cache)],
) -> SectorSummaryService:
    """Construct the configured sector summary SDK service (cached when Redis is on)."""
    return ServiceFactory(SDKSettings(), response_cache=cache).create_sector_summary_service()


def get_sector_leadership_service(
    cache: Annotated[ResponseCache | None, Depends(get_response_cache)],
) -> SectorLeadershipService:
    """Construct leadership on the configured summary SDK service (shares its cache)."""
    return ServiceFactory(SDKSettings(), response_cache=cache).create_sector_leadership_service()
