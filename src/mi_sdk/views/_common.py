"""Small helpers shared by the LLM view mappers (presentation layer only)."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any


def num(value: Any, places: int | None = None) -> float | None:
    """Decimal, str, int or float -> float; None and non-numeric stay None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(Decimal(str(value)))
    except (InvalidOperation, ValueError):
        return None
    if result != result or result in (float("inf"), float("-inf")):
        return None
    return round(result, places) if places is not None else result


def ratio_pct(value: Any, places: int = 2) -> float | None:
    """Decimal ratio -> percent (0.2039 -> 20.39)."""
    number = num(value)
    return None if number is None else round(number * 100, places)


def safe_div(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return numerator / denominator


def signed_pct(value: float | None, places: int = 2) -> str:
    return "n/a" if value is None else f"{value:+,.{places}f}%"


def money(value: float | None) -> str:
    return "n/a" if value is None else f"${value:,.2f}"


def scaled(value: float | None) -> str:
    """Large counts and amounts: 1.23T, 4.56B, 7.89M, 12.3K."""
    if value is None:
        return "n/a"
    for size, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= size:
            return f"{value / size:,.1f}{suffix}"
    return f"{value:,.0f}"


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def trim_errors(errors: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Errors reduced to what a model needs: which symbol and why."""
    return [
        {"symbol": error.get("symbol"), "message": error.get("message")} for error in errors or []
    ]


_ABBREVIATIONS = ("Inc.", "Corp.", "Co.", "Ltd.", "Inc", "U.S.", "e.g.", "i.e.", "No.", "St.")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


def first_sentences(text: Any, count: int = 2) -> str | None:
    """First `count` sentences, not splitting after common abbreviations."""
    if not isinstance(text, str) or not text.strip():
        return None
    parts: list[str] = []
    buffer = ""
    for piece in _SENTENCE_END.split(text.strip()):
        buffer = f"{buffer} {piece}" if buffer else piece
        if buffer.endswith(_ABBREVIATIONS) or re.search(r"\b[A-Z]\.$", buffer):
            continue
        parts.append(buffer)
        buffer = ""
        if len(parts) == count:
            break
    if buffer and len(parts) < count:
        parts.append(buffer)
    return " ".join(parts)


def llm_envelope(
    records_key: str,
    records: list[Any],
    definitions: dict[str, Any],
    errors: list[dict[str, Any]] | None,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "view": "llm",
        **extra,
        "definitions": definitions,
        records_key: records,
        "errors": trim_errors(errors),
    }
