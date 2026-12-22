"""LLM view of /technical/relative-strength (input: the standard JSON)."""

from __future__ import annotations

from typing import Any

from ._common import llm_envelope, num


def to_llm(standard: dict[str, Any]) -> dict[str, Any]:
    benchmark = standard.get("benchmark") or {}
    bench_symbol = benchmark.get("symbol", "SPY")
    bench_returns = {p["period"]: num(p.get("returnPct"), 2) for p in benchmark.get("periods", [])}
    records = []
    for item in standard.get("relativeStrength", []):
        rows, phrases, beat, scored = [], [], 0, 0
        for period in item.get("periods", []):
            code, status = period["period"], period.get("status")
            if status != "ok":
                rows.append({"period": code, "status": status})
                continue
            ret, excess = num(period.get("returnPct"), 2), num(period.get("excessReturnPct"), 2)
            ratio, won = num(period.get("rsRatio"), 4), period.get("outperformedBenchmark")
            scored += 1
            beat += 1 if won else 0
            rows.append(
                {
                    "period": code,
                    "returnPct": ret,
                    "benchmarkReturnPct": bench_returns.get(code),
                    "excessReturnPct": excess,
                    "rsRatio": ratio,
                    "outperformed": won,
                }
            )
            phrases.append(f"{code} {excess:+.2f} pp" if excess is not None else f"{code} n/a")
        if scored:
            text = (
                f"{item['symbol']} beat {bench_symbol} in {beat} of {scored} "
                f"period{'s' if scored != 1 else ''}; excess return {', '.join(phrases)}."
            )
        else:
            text = f"Not enough history for {item['symbol']} in the requested periods."
        records.append(
            {
                "symbol": item["symbol"],
                "outperformedIn": f"{beat} of {scored}",
                "interpretation": text,
                "periods": rows,
            }
        )
    definitions = {
        "returnPct": "Dividend-adjusted return over the period, in %.",
        "excessReturnPct": f"Stock return minus {bench_symbol} return, in percentage points.",
        "rsRatio": f"(1 + stock return) ÷ (1 + {bench_symbol} return); above 1 = outperformed.",
        "status": "insufficient_history = not enough sessions for that period; not_meaningful = ratio undefined.",
    }
    return llm_envelope(
        "relativeStrength",
        records,
        definitions,
        standard.get("errors"),
        asOfDate=standard.get("asOfDate"),
        benchmark={"symbol": bench_symbol, "returnPctByPeriod": bench_returns},
    )
