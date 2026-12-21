"""Technical commands: `mi technical relative-strength --symbols NVDA,MSFT`."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import typer
from rich.console import Console
from rich.table import Table

from ..config.settings import SDKSettings
from ..factory import ServiceFactory
from ..services.exceptions import MarketDataError
from ..services.technical_service import DEFAULT_BENCHMARK, DEFAULT_PERIODS, TECHNICAL_PERIODS

technical_app = typer.Typer(help="Technical analysis: price history and comparative performance")
console = Console()

NA = "—"


def _pct(value: Any) -> str:
    return NA if value is None else f"{value:+,.2f}%"


def _pp(value: Any) -> str:
    return NA if value is None else f"{value:+,.2f} pp"


def _ratio(value: Any) -> str:
    return NA if value is None else f"{value:.4f}"


def _table(result: dict[str, Any]) -> Table:
    benchmark = result["benchmark"]
    table = Table(
        title=f"Relative strength vs {benchmark['symbol']} (as of {result['asOfDate']})",
        caption=(
            "Dim rows: benchmark. Returns are dividend-adjusted. "
            "Excess = stock − benchmark. RS ratio > 1 = outperformed."
        ),
    )
    table.add_column("Symbol", no_wrap=True)
    table.add_column("Period", no_wrap=True)
    table.add_column("Start", no_wrap=True)
    table.add_column("End", no_wrap=True)
    for name in ("Return", "Excess", "RS ratio"):
        table.add_column(name, justify="right", no_wrap=True)
    for period in benchmark["periods"]:
        table.add_row(
            benchmark["symbol"],
            period["period"],
            period["startDate"],
            period["endDate"],
            _pct(period["returnPct"]),
            NA,
            NA,
            style="dim",
        )
    for item in result["relativeStrength"]:
        table.add_section()
        for period in item["periods"]:
            excess = period["excessReturnPct"]
            style = None if excess is None else ("green" if excess > 0 else "red")
            table.add_row(
                item["symbol"],
                period["period"],
                period["startDate"] or NA,
                period["endDate"] or NA,
                _pct(period["returnPct"]),
                _pp(excess),
                _ratio(period["rsRatio"]),
                style=style,
            )
    return table


@technical_app.command("relative-strength")
def relative_strength(
    symbols: str = typer.Option(
        ..., "--symbols", "-s", help="Comma-separated stock symbols (1–10), e.g. NVDA,MSFT"
    ),
    benchmark: str = typer.Option(
        DEFAULT_BENCHMARK, "--benchmark", "-b", help="Benchmark symbol (default SPY)"
    ),
    periods: str | None = typer.Option(
        None,
        "--periods",
        "-p",
        help=(
            f"Comma-separated periods: {', '.join(TECHNICAL_PERIODS)}; "
            f"default {','.join(DEFAULT_PERIODS)}"
        ),
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the raw result as JSON"),
) -> None:
    """Show each stock's excess return and RS ratio vs a benchmark."""
    requested = [value.strip() for value in symbols.split(",") if value.strip()]
    try:
        service = ServiceFactory(SDKSettings()).create_technical_service()
        result = asyncio.run(service.get_relative_strength(requested, benchmark, periods))
    except MarketDataError as exc:
        console.print(f"[bold red]Error ({exc.error_code}):[/bold red] {exc.message}")
        raise typer.Exit(code=1) from None
    if as_json:
        typer.echo(json.dumps(result, indent=2, default=str))
        return
    console.print(_table(result))
    for error in result["errors"]:
        console.print(f"[yellow]{error['symbol']}[/yellow]: {error['code']} — {error['message']}")
