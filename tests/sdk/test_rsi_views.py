"""LLM view of RSI responses.

Run: uv run pytest tests/sdk/test_rsi_views.py --no-cov -q
"""

from typing import Any

from mi_sdk.views.rsi import to_llm


def standard() -> dict[str, Any]:
    history = [{"date": f"2026-12-{d:02d}", "close": "100", "rsi": 50.0 + d} for d in range(6, 16)]
    return {
        "asOfDate": "2026-12-15",
        "periodLength": 14,
        "timeframe": "1day",
        "rsi": [
            {
                "symbol": "NVDA",
                "status": "ok",
                "date": "2026-12-15",
                "close": "178.45",
                "rsi": 62.45,
                "previousRsi": 58.2,
                "rsiChange": 4.25,
                "rsiTrend": "RISING",
                "zone": "STRONG_BULLISH",
                "momentum": "BULLISH",
                "overbought": False,
                "oversold": False,
                "history": history,
            },
            {"symbol": "NEW", "status": "insufficient_history", "rsi": None, "history": []},
        ],
        "errors": [
            {"symbol": "BAD", "code": "SYMBOL_NOT_FOUND", "message": "nope", "retryable": False}
        ],
        "summary": {"requested": 3, "successful": 2, "failed": 1},
    }


def test_llm_view() -> None:
    view = to_llm(standard())
    assert (view["view"], view["periodLength"], view["timeframe"]) == ("llm", 14, "1day")
    nvda, new = view["stocks"]
    assert nvda["interpretation"] == (
        "RSI(14) 62.45, up from 58.20: strong bullish momentum; neither overbought nor oversold."
    )
    assert nvda["rsi5SessionsAgo"] == 60.0
    assert "history" not in nvda and "close" not in nvda
    assert new == {
        "symbol": "NEW",
        "status": "insufficient_history",
        "note": "Not enough completed sessions to compute RSI for this period.",
    }
    assert view["errors"] == [{"symbol": "BAD", "message": "nope"}] and "summary" not in view
    assert "OVERSOLD" in view["definitions"]["zones"]


def test_overbought_wording() -> None:
    data = standard()
    data["rsi"][0].update(
        rsi=74.1, zone="OVERBOUGHT", overbought=True, rsiTrend="FLAT", previousRsi=73.5
    )
    text = to_llm(data)["stocks"][0]["interpretation"]
    assert text == (
        "RSI(14) 74.10, little changed from 73.50: overbought; strong advance that may be "
        "stretched."
    )
