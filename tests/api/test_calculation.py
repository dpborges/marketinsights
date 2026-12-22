"""Run: .venv/Scripts/python.exe -m pytest tests/api/test_calculation.py --no-cov"""

from collections.abc import AsyncIterator
from decimal import Decimal
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI

from mi_api.config import APISettings, Environment
from mi_api.dependencies.calculation import get_calculation_service
from mi_api.main import create_app
from mi_sdk.services.calculation_service import CalculationService
from mi_sdk.services.exceptions import MarketDataError


@pytest.fixture
def service() -> AsyncMock:
    source = AsyncMock(spec=CalculationService)
    source.get_stop_loss.side_effect = lambda symbols, horizons: {
        "companies": [
            {
                "symbol": symbol,
                "currentPrice": 100.0,
                "horizons": {
                    horizon: {
                        "stopLoss": {
                            "price": 90.123456789,
                            "downsidePct": 9.876543211,
                            "method": "SUPPORT_ATR",
                        },
                        "support": {"price": 95.0, "strength": 0.8, "touches": 3},
                        "volatility": {
                            "atr": 2.0,
                            "atrPeriod": 14,
                            "atrTimeframe": "WEEKLY" if horizon == "LONG" else "DAILY",
                            "bufferMultiplier": 2.0,
                        },
                    }
                    for horizon in horizons
                },
            }
            for symbol in symbols
        ],
        "errors": [],
        "summary": {"requested": len(symbols), "successful": len(symbols), "failed": 0},
    }
    source.get_risk_reward.side_effect = lambda symbols, horizons: {
        "companies": [
            {
                "symbol": symbol,
                "currentPrice": Decimal("180.00"),
                "targetPrice": Decimal("210.00"),
                "horizons": {
                    horizon: {
                        "stopLoss": Decimal("170.00"),
                        "risk": Decimal("10.00"),
                        "reward": Decimal("30.00"),
                        "riskRewardRatio": Decimal("3.00"),
                        "upsidePct": Decimal("16.67"),
                        "downsidePct": Decimal("5.56"),
                        "riskLevel": "very low",
                    }
                    for horizon in horizons
                },
            }
            for symbol in symbols
        ],
        "errors": [],
        "summary": {"requested": len(symbols), "successful": len(symbols), "failed": 0},
    }
    return source


ENDPOINTS = {"stop-loss": "get_stop_loss", "risk-reward": "get_risk_reward"}


@pytest.fixture
def application(service: AsyncMock) -> FastAPI:
    app = create_app(APISettings(app_env=Environment.TEST))
    app.dependency_overrides[get_calculation_service] = lambda: service
    return app


@pytest.fixture
async def client(application: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application, raise_app_exceptions=False),
        base_url="http://testserver",
    ) as api_client:
        yield api_client


@pytest.mark.parametrize(
    "symbols,horizons,expected_symbols,expected_horizons",
    [
        ("META", "SHORT,MEDIUM", ["META"], ["SHORT", "MEDIUM"]),
        ("IBM", "short,medium", ["IBM"], ["SHORT", "MEDIUM"]),
        ("AAPL", "short", ["AAPL"], ["SHORT"]),
        (",META,APPL", "SHORT,medium,LONG", ["META", "APPL"], ["SHORT", "MEDIUM", "LONG"]),
        (" meta ,META,,msft, ", " short ,SHORT,long ", ["META", "MSFT"], ["SHORT", "LONG"]),
        (",".join(f"SYM{i}" for i in range(10)), None, [f"SYM{i}" for i in range(10)], ["SHORT"]),
        (",".join(["META"] * 11), None, ["META"], ["SHORT"]),
    ],
)
async def test_success(
    client: httpx.AsyncClient,
    service: AsyncMock,
    symbols: str,
    horizons: str | None,
    expected_symbols: list[str],
    expected_horizons: list[str],
) -> None:
    params = {"symbols": symbols}
    if horizons is not None:
        params["horizons"] = horizons
    response = await client.get("/api/v1/calculation/stop-loss", params=params)
    assert response.status_code == 200
    assert response.json() == service.get_stop_loss.side_effect(expected_symbols, expected_horizons)
    service.get_stop_loss.assert_awaited_once_with(expected_symbols, expected_horizons)


@pytest.mark.parametrize("endpoint", list(ENDPOINTS))
@pytest.mark.parametrize(
    "params,parameter,message",
    [
        ({}, "symbols", "No symbols provided"),
        ({"symbols": ""}, "symbols", "No symbols provided"),
        ({"symbols": " , , "}, "symbols", "No symbols provided"),
        (
            {"symbols": ",".join(f"SYM{i}" for i in range(11))},
            "symbols",
            "10 symbol request limit exceeded",
        ),
        ({"symbols": "ME TA"}, "symbols", "Each symbol must be a single stock symbol"),
        ({"symbols": "META", "horizons": ""}, "horizons", "No horizons provided"),
        ({"symbols": "META", "horizons": " , "}, "horizons", "No horizons provided"),
        (
            {"symbols": "META", "horizons": "short,invalid"},
            "horizons",
            "Invalid horizon value provided",
        ),
        ({"symbols": "META", "horizons": "short,"}, "horizons", "Invalid horizon value provided"),
    ],
)
async def test_validation_before_construction(
    client: httpx.AsyncClient,
    application: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    params: dict[str, str],
    parameter: str,
    message: str,
    endpoint: str,
) -> None:
    application.dependency_overrides.clear()
    factory = Mock(side_effect=AssertionError("Must validate before construction"))
    monkeypatch.setattr("mi_api.dependencies.calculation.ServiceFactory", factory)
    response = await client.get(f"/api/v1/calculation/{endpoint}", params=params)
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["message"] == message
    assert error["parameter"] == parameter
    assert error["retryable"] is False
    factory.assert_not_called()


@pytest.mark.parametrize("all_failed", [False, True])
async def test_item_failures(
    client: httpx.AsyncClient,
    service: AsyncMock,
    all_failed: bool,
) -> None:
    failed = ["META", "IBM"] if all_failed else ["IBM"]
    payload = service.get_stop_loss.side_effect([] if all_failed else ["META"], ["SHORT"])
    payload["errors"] = [
        {"symbol": symbol, "code": "SYMBOL_NOT_FOUND", "message": "Not found", "retryable": False}
        for symbol in failed
    ]
    payload["summary"] = {"requested": 2, "successful": 2 - len(failed), "failed": len(failed)}
    service.get_stop_loss.side_effect = None
    service.get_stop_loss.return_value = payload
    response = await client.get("/api/v1/calculation/stop-loss?symbols=META,IBM")
    assert response.status_code == 200
    assert response.json() == payload


@pytest.mark.parametrize("endpoint", list(ENDPOINTS))
@pytest.mark.parametrize(
    "code,status",
    [
        ("BAD_REQUEST", 400),
        ("INVALID_API_KEY", 401),
        ("FORBIDDEN_PLAN_LIMIT", 403),
        ("SYMBOL_NOT_FOUND", 404),
        ("PROVIDER_UNAUTHORIZED", 502),
        ("PROVIDER_ERROR", 502),
        ("RATE_LIMIT_EXCEEDED", 503),
        ("PROVIDER_UNAVAILABLE", 503),
        ("PROVIDER_TIMEOUT", 504),
        ("UNKNOWN_ERROR", 500),
    ],
)
async def test_sdk_exception_mapping(
    client: httpx.AsyncClient,
    service: AsyncMock,
    code: str,
    status: int,
    endpoint: str,
) -> None:
    getattr(service, ENDPOINTS[endpoint]).side_effect = MarketDataError(
        "Operation failed",
        code,
        provider="private-provider",
        retryable=True,
    )
    response = await client.get(f"/api/v1/calculation/{endpoint}?symbols=META")
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert "private-provider" not in response.text


async def test_invalid_response(client: httpx.AsyncClient, service: AsyncMock) -> None:
    service.get_stop_loss.side_effect = None
    service.get_stop_loss.return_value = {
        "companies": [{}],
        "errors": [],
        "summary": {"requested": 1, "successful": 1, "failed": 0},
    }
    assert (await client.get("/api/v1/calculation/stop-loss?symbols=META")).status_code == 500


async def test_dependency_wiring(
    client: httpx.AsyncClient,
    application: FastAPI,
    service: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application.dependency_overrides.clear()
    factory = Mock()
    factory.return_value.create_calculation_service.return_value = service
    monkeypatch.setattr("mi_api.dependencies.calculation.ServiceFactory", factory)
    assert (await client.get("/api/v1/calculation/stop-loss?symbols=META")).status_code == 200
    factory.return_value.create_calculation_service.assert_called_once_with()
    service.get_stop_loss.assert_awaited_once_with(["META"], ["SHORT"])


async def test_openapi(client: httpx.AsyncClient) -> None:
    schema = (await client.get("/openapi.json")).json()
    for endpoint in ENDPOINTS:
        operation = schema["paths"][f"/api/v1/calculation/{endpoint}"]["get"]
        assert operation["tags"] == ["calculation"]
        assert {"200", "400", "503", "504"} <= set(operation["responses"])
        assert {p["name"] for p in operation["parameters"]} == {"symbols", "horizons", "view"}
    assert (await client.get("/docs")).status_code == 200


# ---------- risk-reward ----------
@pytest.mark.parametrize(
    "params,expected_symbols,expected_horizons",
    [
        ({"symbols": "aapl"}, ["AAPL"], ["SHORT"]),
        (
            {"symbols": "AAPL,msft", "horizons": "medium,SHORT"},
            ["AAPL", "MSFT"],
            ["MEDIUM", "SHORT"],
        ),
    ],
)
async def test_risk_reward_success(
    client: httpx.AsyncClient,
    service: AsyncMock,
    params: dict[str, str],
    expected_symbols: list[str],
    expected_horizons: list[str],
) -> None:
    response = await client.get("/api/v1/calculation/risk-reward", params=params)
    assert response.status_code == 200
    service.get_risk_reward.assert_awaited_once_with(expected_symbols, expected_horizons)
    body = response.json()
    assert [c["symbol"] for c in body["companies"]] == expected_symbols
    first = body["companies"][0]
    assert (first["currentPrice"], first["targetPrice"]) == ("180.00", "210.00")
    assert list(first["horizons"]) == expected_horizons
    assert first["horizons"][expected_horizons[0]] == {
        "stopLoss": "170.00",
        "risk": "10.00",
        "reward": "30.00",
        "riskRewardRatio": "3.00",
        "upsidePct": "16.67",
        "downsidePct": "5.56",
        "riskLevel": "very low",
    }


async def test_risk_reward_item_failures(client: httpx.AsyncClient, service: AsyncMock) -> None:
    payload = service.get_risk_reward.side_effect(["AAPL"], ["SHORT"])
    payload["errors"] = [
        {"symbol": "IBM", "code": "INVALID_STOP_LOSS", "message": "Stop.", "retryable": False}
    ]
    payload["summary"] = {"requested": 2, "successful": 1, "failed": 1}
    service.get_risk_reward.side_effect = None
    service.get_risk_reward.return_value = payload
    response = await client.get("/api/v1/calculation/risk-reward?symbols=AAPL,IBM")
    assert response.status_code == 200
    assert response.json()["errors"] == payload["errors"]
    assert response.json()["summary"] == payload["summary"]


async def test_risk_reward_invalid_response(client: httpx.AsyncClient, service: AsyncMock) -> None:
    payload = service.get_risk_reward.side_effect(["AAPL"], ["SHORT"])
    payload["companies"][0]["horizons"]["SHORT"]["riskLevel"] = "extreme"
    service.get_risk_reward.side_effect = None
    service.get_risk_reward.return_value = payload
    assert (await client.get("/api/v1/calculation/risk-reward?symbols=AAPL")).status_code == 500


VIEW_ROUTES = [
    ("/api/v1/calculation/stop-loss", {"symbols": "AAPL"}, "companies"),
    ("/api/v1/calculation/risk-reward", {"symbols": "AAPL"}, "companies"),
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
