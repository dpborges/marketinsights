"""Earnings adapter and manual runner coverage without live API calls."""

import json
from unittest.mock import AsyncMock

import httpx
import pytest

from mi_sdk.providers.common.exceptions import ProviderError
from mi_sdk.providers.fmp import fmp_earnings_run
from mi_sdk.providers.fmp.fmp_earnings import FMPEarningsAdapter

URL = "https://financialmodelingprep.com/stable/income-statement-growth"
REQUEST = httpx.Request("GET", "https://example.test")


@pytest.fixture
def http_get(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    get = AsyncMock()
    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    return get


def adapter() -> FMPEarningsAdapter:
    return FMPEarningsAdapter(api_key="secret")


@pytest.mark.parametrize(
    "payload",
    [
        [{"symbol": "IBM", "date": "2026-09-30", "period": "Q3", "growthRevenue": 0.05}],
        [],
    ],
)
async def test_raw_response_and_defaults(http_get: AsyncMock, payload: object) -> None:
    http_get.return_value = httpx.Response(200, json=payload, request=REQUEST)
    assert await adapter().get_quarterly_earnings(" ibm ") == payload
    http_get.assert_awaited_once_with(
        URL, params={"symbol": "IBM", "period": "quarter", "limit": "8", "apikey": "secret"}
    )


async def test_period_and_limit_are_passed(http_get: AsyncMock) -> None:
    http_get.return_value = httpx.Response(200, json=[], request=REQUEST)
    await adapter().get_quarterly_earnings("ORCL", period="Annual", limit=4)
    assert http_get.await_args.kwargs["params"]["period"] == "annual"
    assert http_get.await_args.kwargs["params"]["limit"] == "4"


@pytest.mark.parametrize(
    ("symbol", "period", "limit"),
    [
        ("", "quarter", 8),
        ("IBM,ORCL", "quarter", 8),
        ("IBM", "FY", 8),
        ("IBM", None, 8),
        ("IBM", "quarter", 0),
        ("IBM", "quarter", 41),
        ("IBM", "quarter", True),
        ("IBM", "quarter", "8"),
    ],
)
async def test_invalid_input_is_rejected_without_io(
    http_get: AsyncMock, symbol: str, period: object, limit: object
) -> None:
    with pytest.raises(ProviderError) as caught:
        await adapter().get_quarterly_earnings(symbol, period, limit)  # type: ignore[arg-type]
    assert caught.value.error_code == "BAD_REQUEST"
    http_get.assert_not_awaited()


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [
        (400, "BAD_REQUEST", False),
        (401, "INVALID_API_KEY", False),
        (402, "FORBIDDEN_PLAN_LIMIT", False),
        (403, "FORBIDDEN_PLAN_LIMIT", False),
        (404, "SYMBOL_NOT_FOUND", False),
        (429, "RATE_LIMIT_EXCEEDED", True),
        (418, "PROVIDER_ERROR", False),
        (503, "PROVIDER_UNAVAILABLE", True),
    ],
)
async def test_http_errors(http_get: AsyncMock, status: int, code: str, retryable: bool) -> None:
    http_get.return_value = httpx.Response(
        status, request=httpx.Request("GET", "https://example.test?apikey=secret")
    )
    with pytest.raises(ProviderError) as caught:
        await adapter().get_quarterly_earnings("IBM")
    assert (caught.value.error_code, caught.value.status_code) == (code, status)
    assert caught.value.retryable is retryable
    assert "secret" not in str(caught.value)
    assert caught.value.__cause__ is None


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (httpx.ReadTimeout("slow"), "PROVIDER_TIMEOUT"),
        (httpx.ConnectError("down"), "PROVIDER_UNAVAILABLE"),
    ],
)
async def test_transport_errors(http_get: AsyncMock, error: Exception, code: str) -> None:
    http_get.side_effect = error
    with pytest.raises(ProviderError) as caught:
        await adapter().get_quarterly_earnings("IBM")
    assert caught.value.error_code == code
    assert caught.value.retryable is True


async def test_invalid_json(http_get: AsyncMock) -> None:
    http_get.return_value = httpx.Response(200, content=b"not json", request=REQUEST)
    with pytest.raises(ProviderError) as caught:
        await adapter().get_quarterly_earnings("IBM")
    assert caught.value.error_code == "PROVIDER_ERROR"


async def test_error_payload(http_get: AsyncMock) -> None:
    http_get.return_value = httpx.Response(
        200, json={"Error Message": "Invalid API KEY"}, request=REQUEST
    )
    with pytest.raises(ProviderError) as caught:
        await adapter().get_quarterly_earnings("IBM")
    assert caught.value.error_code == "PROVIDER_ERROR"


def test_missing_key_is_a_configuration_error() -> None:
    with pytest.raises(ProviderError) as caught:
        FMPEarningsAdapter(api_key=" ")
    assert caught.value.error_code == "CONFIGURATION_ERROR"


# ---------- runner ----------
@pytest.fixture
def runner_adapter(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    instance = AsyncMock()
    instance.get_quarterly_earnings.return_value = [{"symbol": "IBM"}]
    monkeypatch.setattr(fmp_earnings_run, "FMPEarningsAdapter", lambda: instance)
    return instance


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["get_quarterly_earnings", "IBM", "quarter", "8"], ("IBM", "quarter", 8)),
        (["get_quarterly_earnings", "ORCL", "annual"], ("ORCL", "annual", 8)),
        (["get_quarterly_earnings", "IBM"], ("IBM", "quarter", 8)),
    ],
)
def test_runner_argument_form(
    runner_adapter: AsyncMock,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    expected: tuple[str, str, int],
) -> None:
    assert fmp_earnings_run.main(argv) == 0
    runner_adapter.get_quarterly_earnings.assert_awaited_once_with(*expected)
    assert json.loads(capsys.readouterr().out) == {"data": [{"symbol": "IBM"}], "error": {}}


def test_runner_interactive(
    runner_adapter: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    answers = iter(["get_quarterly_earnings", "IBM", "", "4"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert fmp_earnings_run.main([]) == 0
    runner_adapter.get_quarterly_earnings.assert_awaited_once_with("IBM", "quarter", 4)


@pytest.mark.parametrize(
    "argv",
    [
        ["unknown"],
        ["get_quarterly_earnings", "IBM", "quarter", "eight"],
        ["get_quarterly_earnings", "IBM", "quarter", "8", "extra"],
    ],
)
def test_runner_rejects_bad_arguments(
    runner_adapter: AsyncMock, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    assert fmp_earnings_run.main(argv) == 1
    assert json.loads(capsys.readouterr().out)["error"]["error_code"] == "BAD_REQUEST"
    runner_adapter.get_quarterly_earnings.assert_not_awaited()


# ---------- get_earnings_reports ----------
REPORTS_URL = "https://financialmodelingprep.com/stable/earnings"


@pytest.mark.parametrize(
    "payload",
    [
        [{"symbol": "NVDA", "date": "2027-02-25", "epsActual": None, "epsEstimated": 1.5}],
        [],
    ],
)
async def test_reports_raw_response_and_default_limit(http_get: AsyncMock, payload: object) -> None:
    http_get.return_value = httpx.Response(200, json=payload, request=REQUEST)
    assert await adapter().get_earnings_reports(" nvda ") == payload
    http_get.assert_awaited_once_with(
        REPORTS_URL, params={"symbol": "NVDA", "limit": "50", "apikey": "secret"}
    )


@pytest.mark.parametrize(
    ("symbol", "limit"),
    [("", 50), ("NVDA,IBM", 50), ("NVDA", 0), ("NVDA", 101), ("NVDA", True), ("NVDA", "5")],
)
async def test_reports_invalid_input_is_rejected_without_io(
    http_get: AsyncMock, symbol: str, limit: object
) -> None:
    with pytest.raises(ProviderError) as caught:
        await adapter().get_earnings_reports(symbol, limit)  # type: ignore[arg-type]
    assert caught.value.error_code == "BAD_REQUEST"
    http_get.assert_not_awaited()


async def test_reports_http_and_transport_errors(http_get: AsyncMock) -> None:
    http_get.return_value = httpx.Response(429, request=REQUEST)
    with pytest.raises(ProviderError) as caught:
        await adapter().get_earnings_reports("NVDA")
    assert (caught.value.error_code, caught.value.retryable) == ("RATE_LIMIT_EXCEEDED", True)
    http_get.side_effect = httpx.ReadTimeout("slow")
    with pytest.raises(ProviderError) as caught:
        await adapter().get_earnings_reports("NVDA")
    assert caught.value.error_code == "PROVIDER_TIMEOUT"


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["get_earnings_reports", "NVDA", "20"], ("NVDA", 20)),
        (["get_earnings_reports", "NVDA"], ("NVDA", 50)),
    ],
)
def test_runner_reports_argument_form(
    runner_adapter: AsyncMock,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    expected: tuple[str, int],
) -> None:
    runner_adapter.get_earnings_reports.return_value = [{"symbol": "NVDA"}]
    assert fmp_earnings_run.main(argv) == 0
    runner_adapter.get_earnings_reports.assert_awaited_once_with(*expected)
    assert json.loads(capsys.readouterr().out) == {"data": [{"symbol": "NVDA"}], "error": {}}


def test_runner_reports_interactive(
    runner_adapter: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner_adapter.get_earnings_reports.return_value = [{"symbol": "NVDA"}]
    answers = iter(["get_earnings_reports", "NVDA", ""])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert fmp_earnings_run.main([]) == 0
    runner_adapter.get_earnings_reports.assert_awaited_once_with("NVDA", 50)


@pytest.mark.parametrize(
    "argv",
    [["get_earnings_reports", "NVDA", "ten"], ["get_earnings_reports", "NVDA", "5", "extra"]],
)
def test_runner_reports_rejects_bad_arguments(
    runner_adapter: AsyncMock, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    assert fmp_earnings_run.main(argv) == 1
    assert json.loads(capsys.readouterr().out)["error"]["error_code"] == "BAD_REQUEST"
    runner_adapter.get_earnings_reports.assert_not_awaited()
