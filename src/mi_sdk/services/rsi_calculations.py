"""Pure RSI math: Wilder's Relative Strength Index, zones, momentum and trend.

Wilder RSI over n periods: the first average gain/loss is the simple mean of
the first n close-to-close changes; later averages are smoothed as
avg = (previous avg × (n − 1) + current) / n. RSI = 100 − 100 / (1 + gain / loss).
Thresholds are module constants so the docs and the LLM view can quote them.
"""

from __future__ import annotations

from collections.abc import Sequence

OVERBOUGHT_ABOVE = 70.0
OVERSOLD_BELOW = 30.0
MOMENTUM_MIDLINE = 50.0
TREND_THRESHOLD = 1.0  # RSI points vs the previous session

# Between OVERSOLD_BELOW and OVERBOUGHT_ABOVE: (upper bound inclusive, zone), bottom-up.
ZONES: tuple[tuple[float, str], ...] = (
    (40.0, "STRONG_BEARISH"),
    (50.0, "MODERATE_BEARISH"),
    (60.0, "MODERATE_BULLISH"),
    (70.0, "STRONG_BULLISH"),
)
ZONE_MEANINGS: dict[str, str] = {
    "OVERBOUGHT": "RSI above 70: overbought; strong advance that may be stretched.",
    "STRONG_BULLISH": "RSI 60–70: strong bullish momentum.",
    "MODERATE_BULLISH": "RSI 50–60: moderate bullish momentum.",
    "MODERATE_BEARISH": "RSI 40–50: moderate bearish momentum.",
    "STRONG_BEARISH": "RSI 30–40: strong bearish momentum.",
    "OVERSOLD": "RSI below 30: oversold; strong decline that may be stretched.",
}


def wilder_rsi(closes: Sequence[float], n: int) -> list[float | None]:
    """RSI per close (same length); None until n changes exist or when undefined."""
    result: list[float | None] = [None] * len(closes)
    if n < 1 or len(closes) <= n:
        return result
    changes = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    avg_gain = sum(max(change, 0.0) for change in changes[:n]) / n
    avg_loss = sum(max(-change, 0.0) for change in changes[:n]) / n
    result[n] = _rsi(avg_gain, avg_loss)
    for index in range(n, len(changes)):
        change = changes[index]
        avg_gain = (avg_gain * (n - 1) + max(change, 0.0)) / n
        avg_loss = (avg_loss * (n - 1) + max(-change, 0.0)) / n
        result[index + 1] = _rsi(avg_gain, avg_loss)
    return result


def _rsi(avg_gain: float, avg_loss: float) -> float | None:
    if avg_loss == 0:
        return None if avg_gain == 0 else 100.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def zone(rsi: float | None) -> str | None:
    if rsi is None:
        return None
    if rsi > OVERBOUGHT_ABOVE:
        return "OVERBOUGHT"
    if rsi < OVERSOLD_BELOW:
        return "OVERSOLD"
    for upper, label in ZONES:
        if rsi <= upper:
            return label
    return "STRONG_BULLISH"  # unreachable: rsi ≤ 70 here


def momentum(rsi: float | None) -> str | None:
    if rsi is None:
        return None
    return "BULLISH" if rsi >= MOMENTUM_MIDLINE else "BEARISH"


def rsi_trend(current: float | None, previous: float | None) -> str | None:
    if current is None or previous is None:
        return None
    change = current - previous
    if change > TREND_THRESHOLD:
        return "RISING"
    if change < -TREND_THRESHOLD:
        return "FALLING"
    return "FLAT"
