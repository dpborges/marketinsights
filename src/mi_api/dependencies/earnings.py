"""Earnings query validation and configured SDK dependency."""

from typing import Annotated

from fastapi import Depends, Query

from mi_api.dependencies.cache import get_response_cache
from mi_api.dependencies.company import get_company_symbols
from mi_api.errors import APIError
from mi_sdk.cache import ResponseCache
from mi_sdk.config.settings import SDKSettings
from mi_sdk.factory import ServiceFactory
from mi_sdk.services.earnings_service import (
    ALL_FIELDS,
    GROWTH_FIELD_GROUPS,
    MAX_LIMIT,
    MAX_SUMMARY_LIMIT,
    EarningsService,
)

QUARTERLY_FIELDS = (*GROWTH_FIELD_GROUPS, ALL_FIELDS)

QuarterlyLimitQuery = Annotated[
    str, Query(description=f"Number of quarters to return, 1 to {MAX_LIMIT}.", examples=["4"])
]
ScoreLimitQuery = Annotated[
    str,
    Query(description=f"Number of quarters to score, 8 to {MAX_LIMIT}.", examples=["8"]),
]
FieldsQuery = Annotated[
    str,
    Query(
        description=(
            "Comma-separated field groups, or all (see /earnings/field-groups). "
            "Anchor fields are always returned."
        ),
    ),
]

EstimatesLimitQuery = Annotated[
    str,
    Query(description=f"Reported quarters to return, 1 to {MAX_LIMIT}.", examples=["2"]),
]

SummaryLimitQuery = Annotated[
    str,
    Query(
        description=f"Reported quarters to evaluate, 1 to {MAX_SUMMARY_LIMIT}.",
        examples=["12"],
    ),
]


def parse_limit(value: str, minimum: int = 1, maximum: int = MAX_LIMIT) -> int:
    text = value.strip()
    if not text.isdigit() or not minimum <= int(text) <= maximum:
        raise APIError(
            "INVALID_QUERY_PARAMETER",
            f"limit must be an integer from {minimum} to {maximum}",
            400,
            parameter="limit",
        )
    return int(text)


def parse_fields(value: str) -> str:
    names = [name.strip().lower() for name in value.split(",") if name.strip()]
    if not names or any(name not in QUARTERLY_FIELDS for name in names):
        raise APIError(
            "INVALID_QUERY_PARAMETER",
            f"Invalid fields. Allowed: {', '.join(QUARTERLY_FIELDS)}",
            400,
            parameter="fields",
            allowed_values=list(QUARTERLY_FIELDS),
        )
    return ",".join(dict.fromkeys(names))


def get_earnings_service(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    cache: Annotated[ResponseCache | None, Depends(get_response_cache)],
) -> EarningsService:
    """Construct the service only after symbol validation succeeds."""
    return ServiceFactory(SDKSettings(), response_cache=cache).create_earnings_service()
