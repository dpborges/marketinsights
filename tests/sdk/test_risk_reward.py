"""Risk-reward pure logic, CalculationService.get_risk_reward and its cache (no live calls).

Run: uv run pytest tests/sdk/test_risk_reward.py --no-cov -q
"""

from datetime import datetime
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import pytest

from mi_sdk import CalculationService, MarketDataError, ServiceFactory, StopLossSettings
from mi_sdk.cache import MARKET_TZ, ResponseCache, WeekdayCalendar, make_key
from mi_sdk.config.settings import MarketProviderSettings, SDKSettings
from mi_sdk.domain.models.risk_reward import RiskLevel
from mi_sdk.domain.models.stop_loss import CompanyStopLoss, StopLoss, Volatility
from mi_sdk.services.risk_reward_calculations import calculate_risk_reward, classify_risk_level

D = Decimal


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for settings_class in (StopLossSettings, SDKSettings, MarketProviderSettings):
        monkeypatch.setitem(settings_class.model_config, "env_file", None)


# ---------- pure logic ----------
def test_worked_example() -> None:
    result = calculate_risk_reward(price=D("180"), target=D("210"), stop=D("170"))
    assert result.model_dump() == {
        "stopLoss": D("170.00"),
        "risk": D("10.00"),
        "reward": D("30.00"),
        "riskRewardRatio": D("3.00"),
        "upsidePct": D("16.67"),
        "downsidePct": D("5.56"),
        "riskLevel": RiskLevel.VERY_LOW,
    }
    assert result.model_dump(mode="json")["riskRewardRatio"] == "3.00"
    assert result.model_dump(mode="json")["riskLevel"] == "very low"


@pytest.mark.parametrize(
    "ratio,level",
    [
        ("5", RiskLevel.VERY_LOW),
        ("3.0", RiskLevel.VERY_LOW),
        ("2.999", RiskLevel.LOW),
        ("2.0", RiskLevel.LOW),
        ("1.999", RiskLevel.MEDIUM),
        ("1.0", RiskLevel.MEDIUM),
        ("0.999", RiskLevel.HIGH),
        ("0.5", RiskLevel.HIGH),
        ("0.499", RiskLevel.VERY_HIGH),
        ("0", RiskLevel.VERY_HIGH),
        ("-2", RiskLevel.VERY_HIGH),
    ],
)
def test_risk_level_bands(ratio: str, level: RiskLevel) -> None:
    assert classify_risk_level(D(ratio)) is level


def test_level_uses_unrounded_ratio() -> None:
    # 29.98 / 10 = 2.998 rounds to "3.00" for display but is still LOW.
    result = calculate_risk_reward(price=D("100"), target=D("129.98"), stop=D("90"))
    assert result.risk_reward_ratio == D("3.00")
    assert result.risk_level is RiskLevel.LOW


def test_target_below_price_gives_negative_reward() -> None:
    result = calculate_risk_reward(price=D("100"), target=D("95"), stop=D("90"))
    assert (result.reward, result.risk_reward_ratio, result.upside_pct) == (
        D("-5.00"),
        D("-0.50"),
        D("-5.00"),
    )
    assert result.risk_level is RiskLevel.VERY_HIGH


@pytest.mark.parametrize(
    "price,target,stop,code",
    [
        ("100", "120", "100", "INVALID_STOP_LOSS"),
        ("100", "120", "105", "INVALID_STOP_LOSS"),
        ("100", "120", "99.996", "INVALID_STOP_LOSS"),
        ("0", "120", "90", "INVALID_PRICE_DATA"),
        ("100", "-1", "90", "INVALID_PRICE_DATA"),
    ],
)
def test_invalid_inputs(price: str, target: str, stop: str, code: str) -> None:
    with pytest.raises(MarketDataError) as caught:
        calculate_risk_reward(D(price), D(target), D(stop))
    assert caught.value.error_code == code
    assert caught.value.retryable is False


@pytest.mark.parametrize(
    "stop,relation",
    [("185", "is at or above"), ("180", "is at or above"), ("179.996", "is too close to")],
)
def test_invalid_stop_message(stop: str, relation: str) -> None:
    with pytest.raises(MarketDataError) as caught:
        calculate_risk_reward(price=D("180"), target=D("210"), stop=D(stop))
    assert caught.value.error_code == "INVALID_STOP_LOSS"
    assert caught.value.message == (
        f"INVALID_STOP_LOSS: stop loss {D(stop).quantize(D('0.01'))} {relation} "
        "the current price 180.00 for a long position."
    )


# ---------- naming: snake_case in Python, camelCase in JSON ----------
def test_models_accept_snake_case_and_dump_camel_case() -> None:
    stop = StopLoss(price=90.0, downside_pct=10.0)
    assert stop.downside_pct == 10.0
    assert stop.model_dump() == {"price": 90.0, "downsidePct": 10.0, "method": "SUPPORT_ATR"}
    assert (
        Volatility.model_validate(
            {"atr": 1.0, "atrPeriod": 14, "atrTimeframe": "DAILY", "bufferMultiplier": 2.0}
        ).atr_period
        == 14
    )
    company = CompanyStopLoss(symbol="AAPL", current_price=100.0, horizons={})
    assert set(company.model_dump(mode="json")) == {"symbol", "currentPrice", "horizons"}
    rr = calculate_risk_reward(price=D("180"), target=D("210"), stop=D("170"))
    assert set(rr.model_dump(mode="json")) == {
        "stopLoss",
        "risk",
        "reward",
        "riskRewardRatio",
        "upsidePct",
        "downsidePct",
        "riskLevel",
    }


# ---------- service ----------
PRICES = {"AAPL": D("180"), "MSFT": D("400.5")}
TARGETS = {"AAPL": 210.0, "MSFT": 450.0}
STOPS = {"SHORT": 170.0, "MEDIUM": 160.0, "LONG": 150.0}


def ok(key: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        key: rows,
        "errors": [],
        "summary": {"requested": len(rows), "successful": len(rows), "failed": 0},
    }


def failed(symbol: str, code: str, retryable: bool = False) -> dict[str, Any]:
    return {
        "companies": [],
        "quotes": [],
        "errors": [{"symbol": symbol, "code": code, "message": "Failed.", "retryable": retryable}],
        "summary": {"requested": 1, "successful": 0, "failed": 1},
    }


@pytest.fixture
def company() -> AsyncMock:
    mock = AsyncMock()
    mock.get_price_quote.side_effect = lambda symbols: ok(
        "quotes",
        [{"symbol": s, "price": PRICES[s], "change": D("1"), "volume": 1} for s in symbols],
    )
    return mock


@pytest.fixture
def analyst() -> AsyncMock:
    mock = AsyncMock()
    mock.get_targets.side_effect = lambda symbols: {
        "priceTargets": [
            {"symbol": s, "high": 999.0, "low": 1.0, "median": TARGETS[s], "consensus": 500.0}
            for s in symbols
        ],
        "errors": [],
    }
    return mock


def stop_loss_result(symbols: list[str], horizons: list[str]) -> dict[str, Any]:
    return ok(
        "companies",
        [
            {
                "symbol": s,
                "currentPrice": 180.0,
                "horizons": {h: {"stopLoss": {"price": STOPS[h]}} for h in horizons},
            }
            for s in symbols
        ],
    )


def make_service(
    company: AsyncMock, analyst: AsyncMock, cache: ResponseCache | None = None
) -> CalculationService:
    service = CalculationService(company, cache=cache, analyst_service=analyst)
    service.get_stop_loss = AsyncMock(side_effect=stop_loss_result)  # type: ignore[method-assign]
    return service


async def test_get_risk_reward(company: AsyncMock, analyst: AsyncMock) -> None:
    service = make_service(company, analyst)
    result = await service.get_risk_reward(["aapl", "MSFT"], ["medium", "SHORT"])
    assert result["summary"] == {"requested": 2, "successful": 2, "failed": 0}
    assert result["errors"] == []
    aapl, msft = result["companies"]
    assert (aapl["symbol"], msft["symbol"]) == ("AAPL", "MSFT")
    assert aapl["currentPrice"] == D("180.00")
    assert aapl["targetPrice"] == D("210.00")
    assert list(aapl["horizons"]) == ["MEDIUM", "SHORT"]
    assert aapl["horizons"]["SHORT"] == {
        "stopLoss": D("170.00"),
        "risk": D("10.00"),
        "reward": D("30.00"),
        "riskRewardRatio": D("3.00"),
        "upsidePct": D("16.67"),
        "downsidePct": D("5.56"),
        "riskLevel": RiskLevel.VERY_LOW,
    }
    # MEDIUM: risk 20, reward 30 -> 1.5 (medium).
    assert aapl["horizons"]["MEDIUM"]["riskRewardRatio"] == D("1.50")
    assert aapl["horizons"]["MEDIUM"]["riskLevel"] is RiskLevel.MEDIUM
    service.get_stop_loss.assert_any_await(["AAPL"], ["MEDIUM", "SHORT"])  # type: ignore[attr-defined]
    company.get_price_quote.assert_any_await(["MSFT"])
    analyst.get_targets.assert_any_await(["MSFT"])


@pytest.mark.parametrize(
    "symbols,horizons",
    [
        ([], ["SHORT"]),
        (["AAPL,MSFT"], ["SHORT"]),
        ([f"SYM{i}" for i in range(11)], ["SHORT"]),
        (["AAPL"], []),
        (["AAPL"], ["WEEKLY"]),
    ],
)
async def test_request_validation_before_io(
    company: AsyncMock, analyst: AsyncMock, symbols: list[str], horizons: list[str]
) -> None:
    service = make_service(company, analyst)
    with pytest.raises(MarketDataError) as caught:
        await service.get_risk_reward(symbols, horizons)
    assert caught.value.error_code == "BAD_REQUEST"
    company.get_price_quote.assert_not_awaited()
    analyst.get_targets.assert_not_awaited()


async def test_missing_analyst_service(company: AsyncMock) -> None:
    service = CalculationService(company)
    with pytest.raises(MarketDataError) as caught:
        await service.get_risk_reward(["AAPL"], ["SHORT"])
    assert caught.value.error_code == "CONFIGURATION_ERROR"


async def test_per_symbol_errors_are_isolated(company: AsyncMock, analyst: AsyncMock) -> None:
    PRICES["BADP"] = PRICES["BADT"] = PRICES["BADS"] = D("100")
    TARGETS["BADP"] = TARGETS["BADT"] = TARGETS["BADS"] = 120.0
    price_quote = company.get_price_quote.side_effect
    company.get_price_quote.side_effect = lambda symbols: (
        failed("BADP", "SYMBOL_NOT_FOUND") if symbols == ["BADP"] else price_quote(symbols)
    )
    targets = analyst.get_targets.side_effect
    analyst.get_targets.side_effect = lambda symbols: (
        {
            "priceTargets": [],
            "errors": [{"symbol": "BADT", "code": "RateLimitError", "message": "x"}],
        }
        if symbols == ["BADT"]
        else targets(symbols)
    )
    service = make_service(company, analyst)
    service.get_stop_loss.side_effect = lambda symbols, horizons: (  # type: ignore[attr-defined]
        failed("BADS", "INSUFFICIENT_HISTORY")
        if symbols == ["BADS"]
        else stop_loss_result(symbols, horizons)
    )
    try:
        result = await service.get_risk_reward(["BADP", "AAPL", "BADT", "BADS"], ["SHORT"])
    finally:
        for symbol in ("BADP", "BADT", "BADS"):
            PRICES.pop(symbol)
            TARGETS.pop(symbol)
    assert [c["symbol"] for c in result["companies"]] == ["AAPL"]
    assert [(e["symbol"], e["code"], e["retryable"]) for e in result["errors"]] == [
        ("BADP", "SYMBOL_NOT_FOUND", False),
        ("BADT", "RATE_LIMIT_EXCEEDED", True),
        ("BADS", "INSUFFICIENT_HISTORY", False),
    ]
    assert result["summary"] == {"requested": 4, "successful": 1, "failed": 3}


async def test_stop_at_or_above_price_is_item_error(company: AsyncMock, analyst: AsyncMock) -> None:
    service = make_service(company, analyst)
    service.get_stop_loss.side_effect = lambda symbols, horizons: ok(  # type: ignore[attr-defined]
        "companies",
        [{"symbol": "AAPL", "horizons": {"SHORT": {"stopLoss": {"price": 185.0}}}}],
    )
    result = await service.get_risk_reward(["AAPL"], ["SHORT"])
    assert result["companies"] == []
    assert result["errors"][0]["code"] == "INVALID_STOP_LOSS"


@pytest.mark.parametrize("median", [None, 0.0, -5.0, "abc", True])
async def test_invalid_target_is_item_error(
    company: AsyncMock, analyst: AsyncMock, median: Any
) -> None:
    analyst.get_targets.side_effect = lambda symbols: {
        "priceTargets": [{"symbol": "AAPL", "median": median}],
        "errors": [],
    }
    result = await make_service(company, analyst).get_risk_reward(["AAPL"], ["SHORT"])
    assert result["errors"][0]["code"] == "INVALID_PRICE_DATA"


async def test_all_unavailable_is_operation_error(company: AsyncMock, analyst: AsyncMock) -> None:
    company.get_price_quote.side_effect = MarketDataError(
        "Down.", "PROVIDER_UNAVAILABLE", retryable=True
    )
    with pytest.raises(MarketDataError) as caught:
        await make_service(company, analyst).get_risk_reward(["AAPL", "MSFT"], ["SHORT"])
    assert caught.value.error_code == "PROVIDER_UNAVAILABLE"


def test_factory_wires_analyst_service() -> None:
    settings = SDKSettings(providers=MarketProviderSettings(fmp_api_key="test-key"))
    service = ServiceFactory(settings).create_calculation_service()
    assert service.analyst_service is not None


# ---------- cache ----------
class FakeCache:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def get_many(self, keys: list[str]) -> dict[str, str]:
        return {key: self.store[key] for key in keys if key in self.store}

    async def set_many(self, items: dict[str, str], expire_at: int) -> None:
        self.store.update(items)


def response_cache(store: FakeCache) -> ResponseCache:
    now = datetime(2026, 12, 16, 10, 0, tzinfo=MARKET_TZ)
    return ResponseCache(store, WeekdayCalendar(), clock=lambda: now, jitter=lambda a, b: 0)


async def test_cache_hit_partial_hit_and_order(company: AsyncMock, analyst: AsyncMock) -> None:
    store = FakeCache()
    service = make_service(company, analyst, cache=response_cache(store))
    first = await service.get_risk_reward(["AAPL"], ["SHORT", "LONG"])
    tag = service._settings_tag
    assert make_key("risk_reward", "v1", "AAPL", "LONG,SHORT", tag) in store.store
    assert company.get_price_quote.await_count == 1

    # Full hit in a different horizon order: no provider calls, Decimals and order restored.
    again = await service.get_risk_reward(["AAPL"], ["LONG", "SHORT"])
    assert company.get_price_quote.await_count == 1
    assert list(again["companies"][0]["horizons"]) == ["LONG", "SHORT"]
    assert again["companies"][0]["horizons"]["SHORT"] == first["companies"][0]["horizons"]["SHORT"]
    assert isinstance(again["companies"][0]["currentPrice"], Decimal)

    # Partial hit: only MSFT is computed.
    await service.get_risk_reward(["AAPL", "MSFT"], ["SHORT", "LONG"])
    assert [call.args[0] for call in company.get_price_quote.await_args_list] == [
        ["AAPL"],
        ["MSFT"],
    ]


async def test_errors_not_cached(company: AsyncMock, analyst: AsyncMock) -> None:
    store = FakeCache()
    service = make_service(company, analyst, cache=response_cache(store))
    service.get_stop_loss.side_effect = lambda symbols, horizons: failed(  # type: ignore[attr-defined]
        symbols[0], "INSUFFICIENT_HISTORY"
    )
    result = await service.get_risk_reward(["AAPL"], ["SHORT"])
    assert result["errors"][0]["code"] == "INSUFFICIENT_HISTORY"
    assert store.store == {}
