"""Technical API routes with the SDK service mocked.

Run: uv run pytest tests/api/test_technical.py --no-cov -q
"""

from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI

from mi_api.config import APISettings, Environment
from mi_api.dependencies.technical import get_technical_service
from mi_api.main import create_app
from mi_sdk.services.exceptions import MarketDataError
from mi_sdk.services.technical_service import DEFAULT_PERIODS, TechnicalService

URL = "/api/v1/technical/relative-strength"


def fake_result(symbols: list[str], benchmark: str, periods: list[str]) -> dict[str, Any]:
    return {
        "asOfDate": "2026-12-21",
        "benchmark": {
            "symbol": benchmark,
            "periods": [
                {
                    "period": period,
                    "startDate": "2026-11-18",
                    "endDate": "2026-12-18",
                    "startPrice": Decimal("600.10"),
                    "endPrice": Decimal("630.11"),
                    "returnPct": 5.0,
                }
                for period in periods
            ],
        },
        "relativeStrength": [
            {
                "symbol": symbol,
                "periods": [
                    {
                        "period": period,
                        "status": "ok",
                        "startDate": "2026-11-18",
                        "endDate": "2026-12-18",
                        "startPrice": Decimal("150.00"),
                        "endPrice": Decimal("168.00"),
                        "returnPct": 12.0,
                        "excessReturnPct": 7.0,
                        "rsRatio": 1.0667,
                        "outperformedBenchmark": True,
                    }
                    for period in periods
                ],
            }
            for symbol in symbols
        ],
        "errors": [],
        "summary": {"requested": len(symbols), "successful": len(symbols), "failed": 0},
    }


@pytest.fixture
def service() -> AsyncMock:
    source = AsyncMock(spec=TechnicalService)
    source.get_relative_strength.side_effect = lambda symbols, benchmark, periods: fake_result(
        symbols, benchmark, periods
    )
    return source


@pytest.fixture
def application(service: AsyncMock) -> FastAPI:
    app = create_app(APISettings(app_env=Environment.TEST))
    app.dependency_overrides[get_technical_service] = lambda: service
    return app


@pytest.fixture
async def client(application: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application, raise_app_exceptions=False),
        base_url="http://testserver",
    ) as api_client:
        yield api_client


async def test_success_camel_case_and_defaults(
    client: httpx.AsyncClient, service: AsyncMock
) -> None:
    response = await client.get(URL, params={"symbols": "nvda, msft"})
    assert response.status_code == 200
    service.get_relative_strength.assert_awaited_once_with(
        ["NVDA", "MSFT"], benchmark="SPY", periods=list(DEFAULT_PERIODS)
    )
    body = response.json()
    assert set(body) == {"asOfDate", "benchmark", "relativeStrength", "errors", "summary"}
    period = body["relativeStrength"][0]["periods"][0]
    assert period == {
        "period": "2W",
        "status": "ok",
        "startDate": "2026-11-18",
        "endDate": "2026-12-18",
        "startPrice": "150.00",
        "endPrice": "168.00",
        "returnPct": 12.0,
        "excessReturnPct": 7.0,
        "rsRatio": 1.0667,
        "outperformedBenchmark": True,
    }
    assert body["benchmark"]["periods"][0]["endPrice"] == "630.11"


async def test_custom_benchmark_and_periods(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get(
        URL, params={"symbols": "NVDA", "benchmark": " qqq ", "periods": "1m,3M,1m"}
    )
    assert response.status_code == 200
    service.get_relative_strength.assert_awaited_once_with(
        ["NVDA"], benchmark="QQQ", periods=["1M", "3M"]
    )


@pytest.mark.parametrize(
    "params,parameter",
    [
        ({"symbols": "NVDA", "periods": "7W"}, "periods"),
        ({"symbols": "NVDA", "periods": "YTD"}, "periods"),
        ({"symbols": "NVDA", "periods": ","}, "periods"),
        ({"symbols": "NVDA", "benchmark": "SPY,QQQ"}, "benchmark"),
        ({"symbols": "NVDA", "benchmark": " "}, "benchmark"),
        ({}, "symbols"),
        ({"symbols": ",".join(f"S{i}" for i in range(11))}, "symbols"),
    ],
)
async def test_invalid_query(
    client: httpx.AsyncClient, service: AsyncMock, params: dict[str, str], parameter: str
) -> None:
    response = await client.get(URL, params=params)
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "INVALID_QUERY_PARAMETER"
    assert error["parameter"] == parameter
    if parameter == "periods":
        assert error["allowedValues"] == ["1D", "2W", "1M", "3M", "6M", "1Y", "3Y", "5Y"]
    service.get_relative_strength.assert_not_awaited()


@pytest.mark.parametrize(
    "code,status",
    [
        ("PROVIDER_UNAVAILABLE", 503),
        ("PROVIDER_TIMEOUT", 504),
        ("SYMBOL_NOT_FOUND", 404),
        ("BAD_REQUEST", 400),
    ],
)
async def test_market_data_errors(
    client: httpx.AsyncClient, service: AsyncMock, code: str, status: int
) -> None:
    service.get_relative_strength.side_effect = MarketDataError("failed", code)
    response = await client.get(URL, params={"symbols": "NVDA"})
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


async def test_openapi_lists_route(client: httpx.AsyncClient) -> None:
    paths = (await client.get("/openapi.json")).json()["paths"]
    parameters = {p["name"] for p in paths[URL]["get"]["parameters"]}
    assert parameters == {"symbols", "benchmark", "periods"}


async def test_dependency_wiring(
    client: httpx.AsyncClient,
    application: FastAPI,
    service: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application.dependency_overrides.clear()
    factory = Mock()
    factory.return_value.create_technical_service.return_value = service
    monkeypatch.setattr("mi_api.dependencies.technical.ServiceFactory", factory)
    response = await client.get(URL, params={"symbols": "NVDA", "periods": "1M"})
    assert response.status_code == 200
    factory.return_value.create_technical_service.assert_called_once_with()


def test_factory_builds_technical_service(monkeypatch: pytest.MonkeyPatch) -> None:
    from mi_sdk.config.settings import SDKSettings
    from mi_sdk.factory import ServiceFactory
    from mi_sdk.providers.fmp.fmp_technical import FMPTechnicalAdapter

    monkeypatch.setenv("MARKET_FMP_API_KEY", "test-key")
    created = ServiceFactory(SDKSettings()).create_technical_service()
    assert isinstance(created, TechnicalService)
    assert isinstance(created.adapter, FMPTechnicalAdapter)
