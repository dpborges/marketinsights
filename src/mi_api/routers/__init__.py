"""API router composition."""

from fastapi import APIRouter

from .admin import router as admin_router
from .analyst import router as analyst_router
from .calculation import router as calculation_router
from .company import router as company_router
from .earnings import router as earnings_router
from .health import router as health_router
from .sector import router as sector_router
from .system import router as system_router
from .technical import router as technical_router


def build_api_router() -> APIRouter:
    """Compose versioned routers."""

    router = APIRouter()
    router.include_router(admin_router)
    router.include_router(analyst_router)
    router.include_router(calculation_router)
    router.include_router(company_router)
    router.include_router(earnings_router)
    router.include_router(sector_router)
    router.include_router(system_router)
    router.include_router(technical_router)
    return router


__all__ = ["build_api_router", "health_router"]
