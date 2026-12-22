"""LLM views of /company/profile, /company/summary and /company/price-quote."""

from __future__ import annotations

import re
from typing import Any

from ._common import first_sentences, llm_envelope, money, num, safe_div, scaled, signed_pct


def _range(text: Any) -> tuple[float | None, float | None]:
    match = re.fullmatch(r"\s*([0-9.]+)\s*-\s*([0-9.]+)\s*", str(text or ""))
    return (float(match[1]), float(match[2])) if match else (None, None)


def _size(market_cap: float | None) -> str:
    if market_cap is None:
        return "market cap n/a"
    for floor, label in (
        (200e9, "mega-cap"),
        (10e9, "large-cap"),
        (2e9, "mid-cap"),
        (300e6, "small-cap"),
    ):
        if market_cap >= floor:
            return label
    return "micro-cap"


def to_llm_profile(standard: dict[str, Any]) -> dict[str, Any]:
    records = []
    for item in standard.get("companies", []):
        price, cap, beta = num(item.get("price")), num(item.get("marketCap")), num(item.get("beta"))
        low, high = _range(item.get("range"))
        position = safe_div(
            None if price is None or low is None else price - low,
            None if high is None or low is None else high - low,
        )
        position_pct = None if position is None else round(position * 100, 1)
        volume, average = num(item.get("volume")), num(item.get("averageVolume"))
        relative = safe_div(volume, average)
        dividend = num(item.get("lastDividend"))
        yield_ = safe_div(dividend, price)
        employees = num(item.get("fullTimeEmployees"))
        parts = [f"{item.get('companyName') or item['symbol']}: {_size(cap)} ({scaled(cap)})"]
        if beta is not None:
            parts.append(f"beta {beta:.2f}")
        if position_pct is not None:
            parts.append(
                f"price {money(price)} at {position_pct:.0f}% of its 52-week range "
                f"({money(low)}–{money(high)})"
            )
        records.append(
            {
                "symbol": item["symbol"],
                "companyName": item.get("companyName"),
                "sector": item.get("sector"),
                "industry": item.get("industry"),
                "businessSummary": first_sentences(item.get("description"), 2),
                "interpretation": "; ".join(parts) + ".",
                "price": price,
                "currency": item.get("currency"),
                "marketCap": cap,
                "beta": beta,
                "rangeLow": low,
                "rangeHigh": high,
                "rangePositionPct": position_pct,
                "changePct": num(item.get("changePercentage"), 2),
                "volume": volume,
                "averageVolume": average,
                "relativeVolume": None if relative is None else round(relative, 2),
                "lastDividend": dividend,
                "dividendYieldPct": None
                if yield_ is None or not dividend
                else round(yield_ * 100, 2),
                "exchange": item.get("exchange"),
                "country": item.get("country"),
                "ceo": item.get("ceo"),
                "fullTimeEmployees": None if employees is None else int(employees),
                "ipoDate": item.get("ipoDate"),
                "isEtf": item.get("isEtf"),
            }
        )
    definitions = {
        "rangePositionPct": "Where the price sits in its 52-week low–high range (0 = low, 100 = high).",
        "relativeVolume": "Today's volume ÷ average volume.",
        "dividendYieldPct": "lastDividend ÷ price × 100 (lastDividend as FMP reports it, usually annual).",
        "size": "Mega ≥ $200B, large ≥ $10B, mid ≥ $2B, small ≥ $300M, else micro.",
        "businessSummary": "First two sentences of the company description.",
    }
    return llm_envelope("companies", records, definitions, standard.get("errors"))


def to_llm_summary(standard: dict[str, Any]) -> dict[str, Any]:
    records = []
    for item in standard.get("companies", []):
        price = num(item.get("price"))
        records.append(
            {
                "symbol": item["symbol"],
                "name": item.get("name"),
                "sector": item.get("sector"),
                "industry": item.get("industry"),
                "price": price,
                "interpretation": (
                    f"{item.get('name') or item['symbol']} ({item.get('sector') or 'n/a'} / "
                    f"{item.get('industry') or 'n/a'}), {money(price)}."
                ),
            }
        )
    definitions = {"price": "Latest price in the listing currency (usually USD)."}
    return llm_envelope("companies", records, definitions, standard.get("errors"))


def to_llm_price_quote(standard: dict[str, Any]) -> dict[str, Any]:
    records = []
    for item in standard.get("quotes", []):
        price, change, volume = (
            num(item.get("price")),
            num(item.get("change")),
            num(item.get("volume")),
        )
        previous = None if price is None or change is None else price - change
        change_pct = safe_div(change, previous)
        change_pct = None if change_pct is None else round(change_pct * 100, 2)
        records.append(
            {
                "symbol": item["symbol"],
                "price": price,
                "changePct": change_pct,
                "interpretation": (
                    f"{money(price)}, {signed_pct(change_pct)} on the day "
                    f"({'n/a' if change is None else f'{change:+,.2f}'}), volume {scaled(volume)}."
                ),
                "change": change,
                "volume": volume,
            }
        )
    definitions = {"changePct": "change ÷ previous close × 100, previous close = price − change."}
    return llm_envelope("quotes", records, definitions, standard.get("errors"))
