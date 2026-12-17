"""Admin API key check for operational endpoints."""

import secrets
from typing import Annotated

from fastapi import Depends, Header, status

from mi_api.config import APISettings
from mi_api.dependencies.settings import get_settings
from mi_api.errors import APIError


def require_admin(
    settings: Annotated[APISettings, Depends(get_settings)],
    x_admin_key: Annotated[str | None, Header(alias="X-Admin-Key")] = None,
) -> None:
    """Allow the request only with the configured `X-Admin-Key`.

    503 when ADMIN_API_KEY is not configured (admin disabled); 401 when the
    header is missing or wrong. Comparison is constant-time.
    """
    if settings.admin_api_key is None or not settings.admin_api_key.get_secret_value():
        raise APIError(
            "ADMIN_DISABLED",
            "Admin endpoints are not configured.",
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    expected = settings.admin_api_key.get_secret_value().encode()
    if x_admin_key is None or not secrets.compare_digest(x_admin_key.encode(), expected):
        raise APIError("UNAUTHORIZED", "Invalid admin key.", status.HTTP_401_UNAUTHORIZED)
