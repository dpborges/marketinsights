"""Technical commands.

mi technical relative-strength --symbols NVDA,MSFT
mi technical volume-analysis --symbols NVDA,MSFT --periods 1W,2W [--view llm]
mi technical rsi --symbols NVDA,AUR [--period-length 14] [--view llm]
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import typer
from rich.console import Console
from rich.table import Table

from ..config.settings import SDKSettings
from ..domain.response_view import ResponseView
from ..factory import ServiceFactory
from ..services.exceptions import MarketDataError
from ..services.technical_service import (
    DEFAULT_BASELINE_DAYS,
    DEFAULT_BENCHMARK,
    DEFAULT_PERIODS,
    DEFAULT_RSI_PERIOD,
    DEFAULT_VOLUME_PERIODS,
    TECHNICAL_PERIODS,
    VOLUME_PERIODS,
)
from ..views import rsi as rsi_view
from ..views.volume_analysis import to_llm, to_standard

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


_SIGNAL_STYLE = {
    "BULLISH_CONFIRMATION": "green",
    "BULLISH_DIVERGENCE": "green",
    "ACCUMULATION": "green",
    "BEARISH_CONFIRMATION": "red",
    "BEARISH_DIVERGENCE": "red",
    "DISTRIBUTION": "red",
    "WEAK_ADVANCE": "yellow",
    "LOW_VOLUME_PULLBACK": "yellow",
}


def _volume_table(view: dict[str, Any]) -> Table:
    table = Table(
        title=(
            f"Volume analysis vs prior {view['baselineDays']}-session baseline "
            f"(as of {view['asOfDate']})"
        ),
        caption="Rel vol = period avg ÷ baseline avg. OBV % = OBV change ÷ period volume.",
    )
    for name in ("Symbol", "Period", "End"):
        table.add_column(name, no_wrap=True)
    for name in ("Price", "Rel vol", "Above avg", "OBV"):
        table.add_column(name, justify="right", no_wrap=True)
    table.add_column("Signal", no_wrap=True)
    last_symbol = None
    for record in view["analyses"]:
        if last_symbol is not None and record["symbol"] != last_symbol:
            table.add_section()
        last_symbol = record["symbol"]
        volume, obv = record["volume"], record["obv"]
        if record["status"] != "ok":
            table.add_row(
                record["symbol"],
                record["period"],
                record["endDate"] or NA,
                NA,
                NA,
                NA,
                NA,
                record["status"],
                style="dim",
            )
            continue
        above = f"{volume['aboveAverageDays']}/{record['tradingDays']}"
        relative = f"{volume['relativeVolume']:.2f}×"
        table.add_row(
            record["symbol"],
            record["period"],
            record["endDate"],
            _pct(record["price"]["changePct"]),
            relative,
            above,
            _pct(obv["changePctOfVolume"]),
            record["volumeSignal"],
            style=_SIGNAL_STYLE.get(record["volumeSignal"]),
        )
    return table


@technical_app.command("volume-analysis")
def volume_analysis(
    symbols: str = typer.Option(
        ..., "--symbols", "-s", help="Comma-separated stock symbols (1–10), e.g. NVDA,MSFT"
    ),
    periods: str | None = typer.Option(
        None,
        "--periods",
        "-p",
        help=(
            f"Comma-separated periods: {', '.join(VOLUME_PERIODS)}; "
            f"default {','.join(DEFAULT_VOLUME_PERIODS)}"
        ),
    ),
    baseline_days: int = typer.Option(
        DEFAULT_BASELINE_DAYS,
        "--baseline-days",
        help="Sessions before each period used as the volume baseline (10–200)",
    ),
    view: ResponseView = typer.Option(  # noqa: B008 (Typer option with an enum type)
        ResponseView.STANDARD,
        "--view",
        help="standard: table of every number; llm: analysis-first JSON for prompts",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the view as JSON"),
) -> None:
    """Show whether volume confirms each stock's recent price move."""
    requested = [value.strip() for value in symbols.split(",") if value.strip()]
    try:
        service = ServiceFactory(SDKSettings()).create_technical_service()
        result = asyncio.run(
            service.get_volume_analysis(requested, periods=periods, baseline_days=baseline_days)
        )
    except MarketDataError as exc:
        console.print(f"[bold red]Error ({exc.error_code}):[/bold red] {exc.message}")
        raise typer.Exit(code=1) from None
    if view is ResponseView.LLM:
        typer.echo(json.dumps(to_llm(result), indent=2, default=str, ensure_ascii=False))
        return
    standard = to_standard(result)
    if as_json:
        typer.echo(json.dumps(standard, indent=2, default=str))
        return
    console.print(_volume_table(standard))
    for error in standard["errors"]:
        console.print(f"[yellow]{error['symbol']}[/yellow]: {error['code']} — {error['message']}")


_ZONE_STYLE = {
    "OVERBOUGHT": "bold red",
    "STRONG_BULLISH": "green",
    "MODERATE_BULLISH": "green",
    "MODERATE_BEARISH": "yellow",
    "STRONG_BEARISH": "red",
    "OVERSOLD": "bold green",
}


def _rsi_table(result: dict[str, Any]) -> Table:
    table = Table(
        title=(
            f"RSI({result['periodLength']}), daily, completed sessions (as of {result['asOfDate']})"
        ),
        caption="Overbought > 70, oversold < 30. Trend = change vs previous session (±1 point).",
    )
    for name in ("Symbol", "Date"):
        table.add_column(name, no_wrap=True)
    for name in ("Close", "RSI", "Prev"):
        table.add_column(name, justify="right", no_wrap=True)
    for name in ("Trend", "Zone"):
        table.add_column(name, no_wrap=True)
    for record in result["rsi"]:
        if record["status"] != "ok":
            table.add_row(
                record["symbol"],
                record["date"] or NA,
                NA,
                NA,
                NA,
                NA,
                record["status"],
                style="dim",
            )
            continue
        previous = record["previousRsi"]
        table.add_row(
            record["symbol"],
            record["date"],
            f"${float(record['close']):,.2f}",
            f"{record['rsi']:.2f}",
            NA if previous is None else f"{previous:.2f}",
            record["rsiTrend"] or NA,
            record["zone"],
            style=_ZONE_STYLE.get(record["zone"]),
        )
    return table


@technical_app.command("rsi")
def rsi(
    symbols: str = typer.Option(
        ..., "--symbols", "-s", help="Comma-separated stock symbols (1–10), e.g. NVDA,AUR"
    ),
    period_length: int = typer.Option(
        DEFAULT_RSI_PERIOD, "--period-length", "-n", help="RSI period in daily sessions (2–50)"
    ),
    view: ResponseView = typer.Option(  # noqa: B008 (Typer option with an enum type)
        ResponseView.STANDARD,
        "--view",
        help="standard: RSI table; llm: analysis-first JSON for prompts",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the standard result as JSON"),
) -> None:
    """Show Wilder RSI, zone and trend from completed daily sessions."""
    requested = [value.strip() for value in symbols.split(",") if value.strip()]
    try:
        service = ServiceFactory(SDKSettings()).create_technical_service()
        result = asyncio.run(service.get_rsi(requested, period_length=period_length))
    except MarketDataError as exc:
        console.print(f"[bold red]Error ({exc.error_code}):[/bold red] {exc.message}")
        raise typer.Exit(code=1) from None
    standard = json.loads(json.dumps(result, default=str))
    if view is ResponseView.LLM:
        typer.echo(json.dumps(rsi_view.to_llm(standard), indent=2, ensure_ascii=False))
        return
    if as_json:
        typer.echo(json.dumps(standard, indent=2))
        return
    console.print(_rsi_table(standard))
    for error in standard["errors"]:
        console.print(f"[yellow]{error['symbol']}[/yellow]: {error['code']} — {error['message']}")
