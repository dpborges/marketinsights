"""Shared LLM-view helpers.

Run: uv run pytest tests/sdk/test_view_helpers.py --no-cov -q
"""

from decimal import Decimal

import pytest

from mi_sdk.views._common import first_sentences, num, ratio_pct, safe_div, scaled, trim_errors


def test_num_and_ratio() -> None:
    assert num("141.44") == 141.44 and num(Decimal("2.5")) == 2.5 and num(3) == 3.0
    assert num(None) is None and num("abc") is None and num(True) is None and num("NaN") is None
    assert num("1.23456", 2) == 1.23
    assert ratio_pct("0.2039") == 20.39 and ratio_pct(None) is None


def test_safe_div_and_scaled() -> None:
    assert safe_div(1, 0) is None and safe_div(None, 2) is None and safe_div(1, 4) == 0.25
    assert scaled(3_394_560_000_000) == "3.4T" and scaled(234_550_756) == "234.6M"
    assert scaled(950) == "950" and scaled(None) == "n/a"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("One. Two. Three.", "One. Two."),
        (
            "Apple Inc. designs phones. It sells Macs. It also sells iPads.",
            "Apple Inc. designs phones. It sells Macs.",
        ),
        (
            "Based in the U.S. it makes chips. It was founded in 1993. More.",
            "Based in the U.S. it makes chips. It was founded in 1993.",
        ),
        ("No full stop at all", "No full stop at all"),
        ("Only one sentence.", "Only one sentence."),
        ("", None),
        (None, None),
    ],
)
def test_first_sentences(text: str | None, expected: str | None) -> None:
    assert first_sentences(text, 2) == expected


def test_trim_errors() -> None:
    errors = [{"symbol": "BAD", "code": "X", "message": "nope", "retryable": False}]
    assert trim_errors(errors) == [{"symbol": "BAD", "message": "nope"}]
    assert trim_errors(None) == []
