"""Earnings routes with the SDK service mocked.

Run: uv run pytest tests/api/test_earnings.py --no-cov -q
"""

from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from mi_api.config import APISettings, Environment
from mi_api.dependencies.earnings import get_earnings_service
from mi_api.main import create_app
from mi_sdk.services.earnings_service import ANCHOR_FIELDS, GROWTH_FIELD_GROUPS, EarningsService
from mi_sdk.services.exceptions import MarketDataError

ANCHORS = {
    "date": "2026-09-30",
    "fiscalYear": "2026",
    "period": "Q3",
    "reportedCurrency": "USD",
}


def batch(records: list[dict[str, Any]], key: str = "earnings") -> dict[str, Any]:
    return {
        key: records,
        "errors": [],
        "summary": {"requested": len(records), "successful": len(records), "failed": 0},
    }


@pytest.fixture
def service() -> AsyncMock:
    source = AsyncMock(spec=EarningsService)
    source.get_quarterly_earnings_growth.side_effect = lambda symbols, period, limit, fields: batch(
        [
            {
                "symbol": symbol,
                "period": period,
                "limit": limit,
                "quarters": [
                    {
                        "symbol": symbol,
                        **ANCHORS,
                        "growthRevenue": Decimal("-0.0034"),
                        "growthEPS": None,
                    }
                ]
                * limit,
            }
            for symbol in symbols
        ]
    )
    source.get_yoy_growth_score.side_effect = lambda symbols, limit: batch(
        [
            {
                "symbol": symbol,
                "date": "2026-11-30",
                "yoyGrowthScore": "Strong",
                "yoyGrowthScoreValue": 8.3,
                "revenueTrend": "Accelerating",
                "limit": limit,
            }
            for symbol in symbols
        ],
        key="earningsGrowth",
    )
    return source


@pytest.fixture
def application(service: AsyncMock) -> FastAPI:
    app = create_app(APISettings(app_env=Environment.TEST))
    app.dependency_overrides[get_earnings_service] = lambda: service
    return app


@pytest.fixture
async def client(application: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application, raise_app_exceptions=False),
        base_url="http://testserver",
    ) as api_client:
        yield api_client


async def test_quarterly_defaults(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get("/api/v1/earnings/quarterly", params={"symbols": "ibm,ORCL"})
    assert response.status_code == 200
    service.get_quarterly_earnings_growth.assert_awaited_once_with(
        ["IBM", "ORCL"], period="quarter", limit=4, fields="headline"
    )
    block = response.json()["earnings"][0]
    assert {key: block[key] for key in ("symbol", "period", "limit")} == {
        "symbol": "IBM",
        "period": "quarter",
        "limit": 4,
    }
    assert "rows" not in block
    assert len(block["quarters"]) == 4
    # Decimal growth values are JSON strings, as market-data.md requires.
    assert block["quarters"][0] == {
        "symbol": "IBM",
        **ANCHORS,
        "growthRevenue": "-0.0034",
        "growthEPS": None,
    }


async def test_quarterly_passes_query_and_ignores_period(
    client: httpx.AsyncClient, service: AsyncMock
) -> None:
    params = {
        "symbols": "IBM",
        "period": "annual",
        "limit": "2",
        "fields": "headline, opex_drivers",
    }
    response = await client.get("/api/v1/earnings/quarterly", params=params)
    assert response.status_code == 200
    service.get_quarterly_earnings_growth.assert_awaited_once_with(
        ["IBM"], period="quarter", limit=2, fields="headline,opex_drivers"
    )


async def test_score_defaults(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get(
        "/api/v1/earnings/yoy-growth-score",
        params={"symbols": "IBM,ORCL", "period": "annual", "fields": "headline"},
    )
    assert response.status_code == 200
    # period and fields are not API parameters: ignored, SDK defaults apply.
    service.get_yoy_growth_score.assert_awaited_once_with(["IBM", "ORCL"], limit=8)
    payload = response.json()
    assert list(payload) == ["earningsGrowth", "errors", "summary"]
    assert payload["earningsGrowth"][1] == {
        "symbol": "ORCL",
        "date": "2026-11-30",
        "yoyGrowthScore": "Strong",
        "yoyGrowthScoreValue": 8.3,
        "revenueTrend": "Accelerating",
        "limit": 8,
    }


async def test_score_limit(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get(
        "/api/v1/earnings/yoy-growth-score", params={"symbols": "IBM", "limit": "12"}
    )
    assert response.status_code == 200
    service.get_yoy_growth_score.assert_awaited_once_with(["IBM"], limit=12)


async def test_field_groups(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get("/api/v1/earnings/field-groups")
    assert response.status_code == 200
    assert response.json() == {
        "anchorFields": list(ANCHOR_FIELDS),
        "fieldGroups": {name: list(fields) for name, fields in GROWTH_FIELD_GROUPS.items()},
    }


@pytest.mark.parametrize(
    ("path", "params", "parameter"),
    [
        ("quarterly", {}, "symbols"),
        ("quarterly", {"symbols": ",".join(f"S{i}" for i in range(11))}, "symbols"),
        ("quarterly", {"limit": "0"}, "limit"),
        ("quarterly", {"limit": "41"}, "limit"),
        ("quarterly", {"limit": "four"}, "limit"),
        ("quarterly", {"fields": "nope"}, "fields"),
        ("quarterly", {"fields": ""}, "fields"),
        ("quarterly", {"fields": "yoy-growth-score"}, "fields"),
        ("yoy-growth-score", {}, "symbols"),
        ("yoy-growth-score", {"limit": "4"}, "limit"),
        ("yoy-growth-score", {"limit": "7"}, "limit"),
        ("yoy-growth-score", {"limit": "41"}, "limit"),
    ],
)
async def test_invalid_query_is_400(
    client: httpx.AsyncClient,
    service: AsyncMock,
    path: str,
    params: dict[str, str],
    parameter: str,
) -> None:
    query = {"symbols": "IBM", **params} if parameter != "symbols" else params
    response = await client.get(f"/api/v1/earnings/{path}", params=query)
    assert response.status_code == 400
    assert response.json()["error"]["parameter"] == parameter
    service.get_quarterly_earnings_growth.assert_not_awaited()
    service.get_yoy_growth_score.assert_not_awaited()


@pytest.mark.parametrize("path", ["quarterly", "yoy-growth-score"])
@pytest.mark.parametrize(
    ("code", "status"), [("PROVIDER_UNAVAILABLE", 503), ("PROVIDER_TIMEOUT", 504)]
)
async def test_operation_errors(
    client: httpx.AsyncClient, service: AsyncMock, path: str, code: str, status: int
) -> None:
    error = MarketDataError("Market data provider is unavailable.", code, retryable=True)
    service.get_quarterly_earnings_growth.side_effect = error
    service.get_yoy_growth_score.side_effect = error
    response = await client.get(f"/api/v1/earnings/{path}", params={"symbols": "IBM"})
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


async def test_routes_in_openapi(client: httpx.AsyncClient) -> None:
    paths = (await client.get("/openapi.json")).json()["paths"]
    for path in ("/api/v1/earnings/quarterly", "/api/v1/earnings/yoy-growth-score"):
        assert {"200", "400", "503", "504"} <= set(paths[path]["get"]["responses"])
    params = {
        path: {p["name"] for p in paths[f"/api/v1/earnings/{path}"]["get"].get("parameters", [])}
        for path in ("quarterly", "yoy-growth-score", "field-groups")
    }
    assert params == {
        "quarterly": {"symbols", "limit", "fields"},
        "yoy-growth-score": {"symbols", "limit"},
        "field-groups": set(),
    }
    defaults = {
        path: next(
            p["schema"].get("default")
            for p in paths[f"/api/v1/earnings/{path}"]["get"]["parameters"]
            if p["name"] == "limit"
        )
        for path in ("quarterly", "yoy-growth-score")
    }
    assert defaults == {"quarterly": "4", "yoy-growth-score": "8"}
    fields = next(
        p["schema"].get("default")
        for p in paths["/api/v1/earnings/quarterly"]["get"]["parameters"]
        if p["name"] == "fields"
    )
    assert fields == "headline"
