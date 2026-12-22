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
from mi_api.dependencies.technical import (
    get_rsi_service,
    get_technical_service,
    get_volume_service,
)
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


def fake_rsi_result(symbols: list[str], period_length: int, timeframe: str) -> dict[str, Any]:
    return {
        "asOfDate": "2026-12-18",
        "periodLength": period_length,
        "timeframe": timeframe,
        "rsi": [
            {
                "symbol": symbol,
                "status": "ok",
                "date": "2026-12-18",
                "close": Decimal("178.45"),
                "rsi": 62.45,
                "previousRsi": 58.2,
                "rsiChange": 4.25,
                "rsiTrend": "RISING",
                "zone": "STRONG_BULLISH",
                "momentum": "BULLISH",
                "overbought": False,
                "oversold": False,
                "history": [
                    {
                        "date": f"2026-12-{day:02d}",
                        "close": Decimal("178.45"),
                        "rsi": 55.0 + day / 10,
                    }
                    for day in range(5, 19)
                    if day not in (6, 7, 13, 14)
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
    source.get_rsi.side_effect = lambda symbols, period_length, timeframe: fake_rsi_result(
        symbols, period_length, timeframe
    )
    source.get_volume_analysis.side_effect = lambda symbols, periods, baseline_days: (
        fake_volume_result(symbols, periods, baseline_days)
    )
    return source


@pytest.fixture
def application(service: AsyncMock) -> FastAPI:
    app = create_app(APISettings(app_env=Environment.TEST))
    app.dependency_overrides[get_technical_service] = lambda: service
    app.dependency_overrides[get_volume_service] = lambda: service
    app.dependency_overrides[get_rsi_service] = lambda: service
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
        assert error["allowedValues"] == ["1D", "1W", "2W", "1M", "3M", "6M", "1Y", "3Y", "5Y"]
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
    assert parameters == {"symbols", "benchmark", "periods", "view"}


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


# ---------- volume analysis ----------
VOLUME_URL = "/api/v1/technical/volume-analysis"


def fake_volume_result(
    symbols: list[str], periods: list[str], baseline_days: int
) -> dict[str, Any]:
    def period_record(period: str) -> dict[str, Any]:
        return {
            "period": period,
            "status": "ok",
            "tradingDays": 10,
            "startDate": "2026-12-07",
            "endDate": "2026-12-18",
            "baselineStartDate": "2026-09-24",
            "baselineEndDate": "2026-12-04",
            "price": {
                "startPrice": Decimal("170.00"),
                "endPrice": Decimal("180.54"),
                "changePct": 6.2,
                "trend": "RISING",
            },
            "volume": {
                "averageDailyVolume": 135000000,
                "baselineAverageVolume": 100000000,
                "baselineDays": baseline_days,
                "relativeVolume": 1.35,
                "volumeChangePct": 35.0,
                "aboveAverageDays": 8,
                "aboveAverageDaysPct": 80.0,
                "classification": "ABOVE_AVERAGE",
            },
            "obv": {
                "startValue": 120000000,
                "endValue": 180000000,
                "changePctOfVolume": 44.44,
                "trend": "RISING",
            },
            "volumeSignal": "BULLISH_CONFIRMATION",
        }

    return {
        "asOfDate": "2026-12-21",
        "baselineDays": baseline_days,
        "volumeAnalysis": [
            {"symbol": s, "periods": [period_record(p) for p in periods]} for s in symbols
        ],
        "errors": [],
        "summary": {"requested": len(symbols), "successful": len(symbols), "failed": 0},
    }


async def test_volume_standard_view_defaults(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get(VOLUME_URL, params={"symbols": "nvda"})
    assert response.status_code == 200
    service.get_volume_analysis.assert_awaited_once_with(
        ["NVDA"], periods=["1W", "2W", "1M"], baseline_days=50
    )
    body = response.json()
    assert body["view"] == "standard" and body["baselineDays"] == 50
    record = body["analyses"][0]
    assert record["symbol"] == "NVDA" and record["period"] == "1W"
    assert record["volume"]["relativeVolume"] == 1.35
    assert record["volume"]["baselineStartDate"] == "2026-09-24"
    assert record["obv"]["startValue"] == 120000000
    assert record["priceTrend"] == "RISING" and record["volumeSignal"] == "BULLISH_CONFIRMATION"
    assert record["price"]["endPrice"] == "180.54"


async def test_volume_llm_view(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get(
        VOLUME_URL,
        params={"symbols": "NVDA", "periods": "2w", "baselineDays": "30", "view": "llm"},
    )
    assert response.status_code == 200
    service.get_volume_analysis.assert_awaited_once_with(["NVDA"], periods=["2W"], baseline_days=30)
    body = response.json()
    assert body["view"] == "llm" and "signals" in body["definitions"]
    record = body["analyses"][0]
    assert record["signal"] == "BULLISH_CONFIRMATION"
    assert record["interpretation"].startswith("Price rose 6.2% over 10 sessions")
    assert record["aboveAverageDays"] == "8 of 10"
    assert "averageDailyVolume" not in record and "summary" not in body


@pytest.mark.parametrize(
    "params,status,parameter",
    [
        ({"periods": "1Y"}, 400, "periods"),
        ({"baselineDays": "5"}, 400, "baselineDays"),
        ({"baselineDays": "abc"}, 400, "baselineDays"),
        ({"view": "xml"}, 422, None),
    ],
)
async def test_volume_invalid_query(
    client: httpx.AsyncClient,
    service: AsyncMock,
    params: dict[str, str],
    status: int,
    parameter: str | None,
) -> None:
    response = await client.get(VOLUME_URL, params={"symbols": "NVDA", **params})
    assert response.status_code == status
    if parameter:
        assert response.json()["error"]["parameter"] == parameter
    service.get_volume_analysis.assert_not_awaited()


@pytest.mark.parametrize("code,status", [("RATE_LIMIT_EXCEEDED", 503), ("PROVIDER_TIMEOUT", 504)])
async def test_volume_market_data_errors(
    client: httpx.AsyncClient, service: AsyncMock, code: str, status: int
) -> None:
    service.get_volume_analysis.side_effect = MarketDataError("failed", code)
    response = await client.get(VOLUME_URL, params={"symbols": "NVDA"})
    assert response.status_code == status


async def test_volume_openapi_and_wiring(
    client: httpx.AsyncClient,
    application: FastAPI,
    service: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = (await client.get("/openapi.json")).json()["paths"]
    parameters = {p["name"] for p in paths[VOLUME_URL]["get"]["parameters"]}
    assert parameters == {"symbols", "periods", "baselineDays", "view"}

    application.dependency_overrides.clear()
    factory = Mock()
    factory.return_value.create_technical_service.return_value = service
    monkeypatch.setattr("mi_api.dependencies.technical.ServiceFactory", factory)
    response = await client.get(VOLUME_URL, params={"symbols": "NVDA"})
    assert response.status_code == 200
    factory.return_value.create_technical_service.assert_called_once_with()


VIEW_ROUTES = [
    ("/api/v1/technical/relative-strength", {"symbols": "NVDA,MSFT"}, "relativeStrength"),
    ("/api/v1/technical/volume-analysis", {"symbols": "NVDA"}, "analyses"),
    ("/api/v1/technical/rsi", {"symbols": "NVDA,AUR"}, "stocks"),
]


# ---------- view=standard|llm (shared ResponseView) ----------
@pytest.mark.parametrize(("path", "params", "records_key"), VIEW_ROUTES)
async def test_view_standard_unchanged_and_llm(
    client: httpx.AsyncClient, path: str, params: dict[str, str], records_key: str
) -> None:
    default = await client.get(path, params=params)
    standard = await client.get(path, params={**params, "view": "standard"})
    assert default.status_code == standard.status_code == 200
    assert default.json() == standard.json()
    assert default.json().get("view") in (None, "standard")  # volume-analysis labels it

    llm = await client.get(path, params={**params, "view": "llm"})
    assert llm.status_code == 200
    body = llm.json()
    assert body["view"] == "llm" and isinstance(body["definitions"], dict)
    assert body[records_key], body
    assert all("interpretation" in record or "horizons" in record for record in body[records_key])
    assert "summary" not in body

    assert (await client.get(path, params={**params, "view": "xml"})).status_code == 422


@pytest.mark.parametrize(("path", "params", "records_key"), VIEW_ROUTES)
async def test_view_listed_in_openapi(
    client: httpx.AsyncClient, path: str, params: dict[str, str], records_key: str
) -> None:
    operation = (await client.get("/openapi.json")).json()["paths"][path]["get"]
    view = next(p for p in operation["parameters"] if p["name"] == "view")
    assert view["schema"]["default"] == "standard"


# ---------- RSI ----------
RSI_URL = "/api/v1/technical/rsi"


async def test_rsi_defaults_and_camel_case(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get(RSI_URL, params={"symbols": "nvda,aur"})
    assert response.status_code == 200
    service.get_rsi.assert_awaited_once_with(["NVDA", "AUR"], period_length=14, timeframe="1day")
    body = response.json()
    assert body["periodLength"] == 14 and body["timeframe"] == "1day"
    record = body["rsi"][0]
    assert record["previousRsi"] == 58.2 and record["rsiTrend"] == "RISING"
    assert record["close"] == "178.45" and len(record["history"]) == 10


async def test_rsi_llm_view(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get(
        RSI_URL, params={"symbols": "NVDA", "periodLength": "9", "timeframe": "1", "view": "llm"}
    )
    assert response.status_code == 200
    service.get_rsi.assert_awaited_once_with(["NVDA"], period_length=9, timeframe="1day")
    stock = response.json()["stocks"][0]
    assert stock["interpretation"].startswith("RSI(9) 62.45, up from 58.20")
    assert stock["rsi5SessionsAgo"] is not None and "history" not in stock


@pytest.mark.parametrize(
    ("params", "parameter"),
    [
        ({"periodLength": "1"}, "periodLength"),
        ({"periodLength": "51"}, "periodLength"),
        ({"periodLength": "x"}, "periodLength"),
        ({"timeframe": "1hour"}, "timeframe"),
    ],
)
async def test_rsi_invalid_query(
    client: httpx.AsyncClient, service: AsyncMock, params: dict[str, str], parameter: str
) -> None:
    response = await client.get(RSI_URL, params={"symbols": "NVDA", **params})
    assert response.status_code == 400
    assert response.json()["error"]["parameter"] == parameter
    service.get_rsi.assert_not_awaited()


async def test_rsi_openapi_and_errors(client: httpx.AsyncClient, service: AsyncMock) -> None:
    paths = (await client.get("/openapi.json")).json()["paths"]
    assert {p["name"] for p in paths[RSI_URL]["get"]["parameters"]} == {
        "symbols",
        "periodLength",
        "timeframe",
        "view",
    }
    service.get_rsi.side_effect = MarketDataError("failed", "PROVIDER_TIMEOUT")
    assert (await client.get(RSI_URL, params={"symbols": "NVDA"})).status_code == 504
