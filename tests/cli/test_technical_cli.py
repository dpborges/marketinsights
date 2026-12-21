"""`mi technical relative-strength` with the service mocked.

Run: uv run pytest tests/cli/test_technical_cli.py --no-cov -q
"""

import json
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from typer.testing import CliRunner

from mi_sdk.cli import technical_cli
from mi_sdk.cli.main import app
from mi_sdk.services.exceptions import MarketDataError

RESULT: dict[str, Any] = {
    "asOfDate": "2026-12-21",
    "benchmark": {
        "symbol": "SPY",
        "periods": [
            {
                "period": "1M",
                "startDate": "2026-11-18",
                "endDate": "2026-12-18",
                "startPrice": Decimal("600"),
                "endPrice": Decimal("630"),
                "returnPct": 5.0,
            }
        ],
    },
    "relativeStrength": [
        {
            "symbol": "NVDA",
            "periods": [
                {
                    "period": "1M",
                    "status": "ok",
                    "startDate": "2026-11-18",
                    "endDate": "2026-12-18",
                    "startPrice": Decimal("150"),
                    "endPrice": Decimal("168"),
                    "returnPct": 12.0,
                    "excessReturnPct": 7.0,
                    "rsRatio": 1.0667,
                    "outperformedBenchmark": True,
                }
            ],
        }
    ],
    "errors": [
        {"symbol": "BAD", "code": "SYMBOL_NOT_FOUND", "message": "nope", "retryable": False}
    ],
    "summary": {"requested": 2, "successful": 1, "failed": 1},
}


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    svc = AsyncMock()
    svc.get_relative_strength.return_value = RESULT
    factory = Mock()
    factory.return_value.create_technical_service.return_value = svc
    monkeypatch.setattr(technical_cli, "ServiceFactory", factory)
    monkeypatch.setattr(technical_cli, "SDKSettings", Mock())
    return svc


def test_table_output(service: AsyncMock) -> None:
    result = CliRunner().invoke(
        app,
        ["technical", "relative-strength", "-s", "nvda,bad", "-b", "qqq", "-p", "1M"],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 0, result.output
    service.get_relative_strength.assert_awaited_once_with(["nvda", "bad"], "qqq", "1M")
    for text in ("Relative strength vs SPY", "+12.00%", "+7.00 pp", "1.0667", "SYMBOL_NOT_FOUND"):
        assert text in result.output


def test_json_output(service: AsyncMock) -> None:
    result = CliRunner().invoke(app, ["technical", "relative-strength", "-s", "NVDA", "--json"])
    assert result.exit_code == 0
    assert json.loads(result.output)["relativeStrength"][0]["periods"][0]["startPrice"] == "150"


def test_error_exit_code(service: AsyncMock) -> None:
    service.get_relative_strength.side_effect = MarketDataError("bad period", "BAD_REQUEST")
    result = CliRunner().invoke(app, ["technical", "relative-strength", "-s", "NVDA"])
    assert result.exit_code == 1
    assert "BAD_REQUEST" in result.output


def test_root_lists_both_domains() -> None:
    result = CliRunner().invoke(app, ["--help"])
    assert "sector" in result.output and "technical" in result.output
