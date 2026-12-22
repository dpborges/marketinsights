"""Technical (price-history) adapter and manual runner coverage without live API calls.

Run: uv run pytest tests/test_fmp_technical.py --no-cov -q
"""

import json
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from mi_sdk.providers.common.exceptions import ProviderError
from mi_sdk.providers.fmp import fmp_technical_run
from mi_sdk.providers.fmp.fmp_technical import FMPTechnicalAdapter

ROWS = [
    {"symbol": "NVDA", "date": "2026-12-18", "adjClose": 180.5, "volume": 1},
    {"symbol": "NVDA", "date": "2026-12-17", "adjClose": 178.25, "volume": 2},
]


@pytest.fixture
def http_get(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    get = AsyncMock()
    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    return get


def response(status: int = 200, *, json: Any = None, text: str | None = None) -> httpx.Response:
    return httpx.Response(
        status,
        json=json,
        text=text,
        request=httpx.Request("GET", "https://example.test?apikey=secret"),
    )


@pytest.mark.parametrize("payload", [ROWS, []])
async def test_adjusted_prices_raw_response(http_get: AsyncMock, payload: object) -> None:
    http_get.return_value = response(json=payload)
    adapter = FMPTechnicalAdapter(api_key="secret")
    assert await adapter.get_adjusted_prices(" nvda ", "2026-12-01", "2026-12-18") == payload
    http_get.assert_awaited_once_with(
        "https://financialmodelingprep.com/stable/historical-price-eod/dividend-adjusted",
        params={"symbol": "NVDA", "from": "2026-12-01", "to": "2026-12-18", "apikey": "secret"},
    )


async def test_daily_prices_raw_response(http_get: AsyncMock) -> None:
    rows = [{"symbol": "NVDA", "date": "2026-12-18", "close": 180.5, "volume": 151234567}]
    http_get.return_value = response(json=rows)
    adapter = FMPTechnicalAdapter(api_key="secret")
    assert await adapter.get_daily_prices("nvda", "2026-06-01", "2026-12-18") == rows
    http_get.assert_awaited_once_with(
        "https://financialmodelingprep.com/stable/historical-price-eod/full",
        params={"symbol": "NVDA", "from": "2026-06-01", "to": "2026-12-18", "apikey": "secret"},
    )


async def test_daily_prices_validates_dates(http_get: AsyncMock) -> None:
    with pytest.raises(ProviderError) as caught:
        await FMPTechnicalAdapter(api_key="secret").get_daily_prices(
            "NVDA", "2026-12-18", "2026-06-01"
        )
    assert caught.value.error_code == "BAD_REQUEST"
    http_get.assert_not_awaited()


@pytest.mark.parametrize(
    "status,code",
    [
        (401, "INVALID_API_KEY"),
        (402, "FORBIDDEN_PLAN_LIMIT"),
        (404, "SYMBOL_NOT_FOUND"),
        (429, "RATE_LIMIT_EXCEEDED"),
        (500, "PROVIDER_UNAVAILABLE"),
    ],
)
async def test_http_errors(http_get: AsyncMock, status: int, code: str) -> None:
    http_get.return_value = response(status)
    with pytest.raises(ProviderError) as caught:
        await FMPTechnicalAdapter(api_key="secret").get_adjusted_prices(
            "NVDA", "2026-12-01", "2026-12-18"
        )
    assert "secret" not in str(caught.value)
    assert caught.value.error_code == code
    assert caught.value.status_code == status
    assert caught.value.retryable == (status == 429 or status >= 500)


@pytest.mark.parametrize(
    "error,match",
    [(httpx.ReadTimeout("secret"), "timed out"), (httpx.ConnectError("secret"), "connect")],
)
async def test_transport_errors(http_get: AsyncMock, error: Exception, match: str) -> None:
    http_get.side_effect = error
    with pytest.raises(ProviderError, match=match) as caught:
        await FMPTechnicalAdapter(api_key="secret").get_adjusted_prices(
            "NVDA", "2026-12-01", "2026-12-18"
        )
    assert caught.value.retryable is True


async def test_invalid_json_and_error_payload(http_get: AsyncMock) -> None:
    adapter = FMPTechnicalAdapter(api_key="secret")
    http_get.return_value = response(text="not JSON")
    with pytest.raises(ProviderError, match="invalid JSON"):
        await adapter.get_adjusted_prices("NVDA", "2026-12-01", "2026-12-18")
    http_get.return_value = response(json={"Error Message": "secret"})
    with pytest.raises(ProviderError) as caught:
        await adapter.get_adjusted_prices("NVDA", "2026-12-01", "2026-12-18")
    assert caught.value.error_code == "PROVIDER_ERROR"


@pytest.mark.parametrize(
    "symbol,from_date,to_date",
    [
        ("", "2026-12-01", "2026-12-18"),
        ("NVDA,MSFT", "2026-12-01", "2026-12-18"),
        ("NVDA", None, "2026-12-18"),
        ("NVDA", "2026-12-1", "2026-12-18"),
        ("NVDA", "2026-02-30", "2026-12-18"),
        ("NVDA", "2026-12-18", "2026-12-01"),
    ],
)
async def test_bad_requests(
    http_get: AsyncMock, symbol: str, from_date: str | None, to_date: str
) -> None:
    with pytest.raises(ProviderError) as caught:
        await FMPTechnicalAdapter(api_key="secret").get_adjusted_prices(symbol, from_date, to_date)
    assert caught.value.error_code == "BAD_REQUEST"
    http_get.assert_not_awaited()


def test_missing_api_key() -> None:
    with pytest.raises(ProviderError) as caught:
        FMPTechnicalAdapter(api_key=" ")
    assert caught.value.error_code == "CONFIGURATION_ERROR"


@pytest.mark.parametrize("interactive", [True, False])
def test_runner(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], interactive: bool
) -> None:
    get_prices = AsyncMock(return_value=ROWS)
    monkeypatch.setattr(FMPTechnicalAdapter, "get_adjusted_prices", get_prices)
    monkeypatch.setenv("MARKET_FMP_API_KEY", "test-key")
    answers = iter(["get_adjusted_prices", "NVDA", "2026-12-01", "2026-12-18"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    args = [] if interactive else ["get_adjusted_prices", "NVDA", "2026-12-01", "2026-12-18"]
    assert fmp_technical_run.main(args) == 0
    get_prices.assert_awaited_once_with("NVDA", "2026-12-01", "2026-12-18")
    assert '"adjClose": 180.5' in capsys.readouterr().out


def test_runner_daily_prices(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    get_daily = AsyncMock(return_value=[{"date": "2026-12-18", "volume": 5}])
    monkeypatch.setattr(FMPTechnicalAdapter, "get_daily_prices", get_daily)
    monkeypatch.setenv("MARKET_FMP_API_KEY", "test-key")
    assert fmp_technical_run.main(["get_daily_prices", "NVDA", "2026-06-01", "2026-12-18"]) == 0
    get_daily.assert_awaited_once_with("NVDA", "2026-06-01", "2026-12-18")
    assert '"volume": 5' in capsys.readouterr().out


@pytest.mark.parametrize("args", [["unknown"], ["get_adjusted_prices", "NVDA"]])
def test_runner_usage_errors(args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert fmp_technical_run.main(args) == 1
    assert json.loads(capsys.readouterr().out)["error"]["error_code"] == "BAD_REQUEST"
