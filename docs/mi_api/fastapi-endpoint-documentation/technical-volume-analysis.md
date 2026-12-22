# Technical: volume analysis

Shows whether trading volume confirms or contradicts each stock's recent price move. For every symbol and period you get:
- relative volume against a baseline
- On-Balance Volume (OBV)
- the price trend
- a combined signal

```
GET /api/v1/technical/volume-analysis?symbols=NVDA,MSFT,AVGO&periods=1W,2W,1M,3M&baselineDays=50&view=standard
```

CLI:
```
uv run mi technical volume-analysis -s NVDA,MSFT -p 1W,2W [--baseline-days 50] [--view llm] [--json]
```

## Parameters

| Parameter | Values | Default | Invalid |
|---|---|---|---|
| `symbols` | 1–10 comma-separated tickers | required | 400 |
| `periods` | `1W` (5 sessions), `2W` (10), `1M` (21), `3M` (63), `6M` (126) | `1W,2W,1M` | 400 with `allowedValues` |
| `baselineDays` | integer 10–200 | `50` | 400 |
| `view` | `standard`, `llm` | `standard` | 422 |

## Data

- **Source:** FMP `historical-price-eod/full` (daily close and volume), through `FMPTechnicalAdapter.get_daily_prices`.
- **Unadjusted closes:** dividends shift a 1W–6M price change by well under a percent. Relative strength uses dividend-adjusted closes instead.
- **Fetch window:** `ceil((longest period + baselineDays) × 1.5) + 14` calendar days, ending today (America/New_York).
- **Partial bar:** during market hours, today's row is intraday.

## Windows

Sessions are counted back from the symbol's latest bar:
- **Period (P):** the last N sessions.
- **Baseline (B):** the `baselineDays` sessions immediately **before** P.

The two windows don't overlap, so a surge isn't averaged into its own baseline.

## Formulas

| Metric | Definition |
|---|---|
| `averageDailyVolume` | mean volume over P |
| `baselineAverageVolume` | mean volume over B |
| `relativeVolume` | averageDailyVolume ÷ baselineAverageVolume (2 dp) |
| `volumeChangePct` | (relativeVolume − 1) × 100 |
| `aboveAverageDays` / `aboveAverageDaysPct` | sessions in P with volume > baseline average; that count ÷ N × 100 |
| `classification` | relativeVolume: `< 0.80` BELOW_AVERAGE · `0.80–1.20` AVERAGE · `1.20–2.00` ABOVE_AVERAGE · `≥ 2.00` VERY_HIGH (lower bounds inclusive) |
| OBV | starts at 0 on the first baseline session; adds the day's volume on an up close, subtracts it on a down close |
| `obv.startValue` / `obv.endValue` | OBV on the last baseline session / last period session |
| `obv.changePctOfVolume` | (endValue − startValue) ÷ total period volume × 100 (range −100 to +100) |
| `obv.trend` | `> +10` RISING · `< −10` FALLING · else FLAT |
| `price.changePct` | last period close vs last baseline close, % |
| `priceTrend` | `> +2.0%` RISING · `< −2.0%` FALLING · else FLAT |

The thresholds are constants in `mi_sdk/services/volume_calculations.py`.

## Signal (first matching rule wins)

| # | Condition | `volumeSignal` |
|---|---|---|
| 1 | price RISING, OBV FALLING | `BEARISH_DIVERGENCE` |
| 2 | price FALLING, OBV RISING | `BULLISH_DIVERGENCE` |
| 3 | price RISING, OBV RISING, volume ABOVE_AVERAGE/VERY_HIGH | `BULLISH_CONFIRMATION` |
| 4 | price FALLING, OBV FALLING, volume ABOVE_AVERAGE/VERY_HIGH | `BEARISH_CONFIRMATION` |
| 5 | price RISING, volume BELOW_AVERAGE | `WEAK_ADVANCE` |
| 6 | price FALLING, volume BELOW_AVERAGE | `LOW_VOLUME_PULLBACK` |
| 7 | price FLAT, volume ABOVE_AVERAGE/VERY_HIGH, OBV RISING / FALLING | `ACCUMULATION` / `DISTRIBUTION` |
| 8 | anything else | `NEUTRAL` |

## Status

| `status` | Meaning |
|---|---|
| `ok` | All metrics computed |
| `insufficient_history` | fewer than N + baselineDays sessions; metrics null |
| `not_meaningful` | a missing volume, or a baseline average of 0; dates are set, metrics null |

A symbol that fails entirely (unknown ticker, provider error) is listed in `errors`, and the other symbols still return.

## Views

The service computes one canonical result (`TechnicalService.get_volume_analysis`). Mappers in `mi_sdk/views/volume_analysis.py` turn it into either view, and each view has its own response model. Both views return one record per (symbol, period).

### `view=standard`

Every number, for applications:

```json
{
  "view": "standard",
  "asOfDate": "2026-12-21",
  "baselineDays": 50,
  "analyses": [
    {
      "symbol": "NVDA",
      "period": "2W",
      "status": "ok",
      "tradingDays": 10,
      "startDate": "2026-12-07",
      "endDate": "2026-12-18",
      "price": { "startPrice": "170.00", "endPrice": "180.54", "changePct": 6.2 },
      "volume": {
        "averageDailyVolume": 135000000,
        "baselineAverageVolume": 100000000,
        "baselineDays": 50,
        "baselineStartDate": "2026-09-24",
        "baselineEndDate": "2026-12-04",
        "relativeVolume": 1.35,
        "volumeChangePct": 35.0,
        "aboveAverageDays": 8,
        "aboveAverageDaysPct": 80.0,
        "classification": "ABOVE_AVERAGE"
      },
      "obv": { "startValue": 120000000, "endValue": 180000000, "changePctOfVolume": 44.44, "trend": "RISING" },
      "priceTrend": "RISING",
      "volumeSignal": "BULLISH_CONFIRMATION"
    }
  ],
  "errors": [],
  "summary": { "requested": 1, "successful": 1, "failed": 0 }
}
```

### `view=llm`

Analysis first, for prompts. Each record leads with the `signal` and a deterministic one-line `interpretation`, followed by the ratios and trends behind it, so a model can check the conclusion.

The view drops these:
- **Raw share counts and OBV levels:** large numbers that mean nothing on their own.
- **Per-record definitions:** a `definitions` block explains each metric, threshold and signal once per response.

```json
{
  "view": "llm",
  "asOfDate": "2026-12-21",
  "baselineDays": 50,
  "definitions": { "window": "...", "relativeVolume": "...", "volumeClassification": "...", "priceTrend": "...", "obvTrend": "...", "signals": { "BULLISH_CONFIRMATION": "..." } },
  "analyses": [
    {
      "symbol": "NVDA",
      "period": "2W",
      "sessions": 10,
      "signal": "BULLISH_CONFIRMATION",
      "interpretation": "Price rose 6.2% over 10 sessions on 1.35× its 50-session baseline volume (8 of 10 days above average), with OBV rising. Volume confirms the advance.",
      "priceTrend": "RISING",
      "priceChangePct": 6.2,
      "volumeClassification": "ABOVE_AVERAGE",
      "relativeVolume": 1.35,
      "volumeChangePct": 35.0,
      "aboveAverageDays": "8 of 10",
      "aboveAverageDaysPct": 80.0,
      "obvTrend": "RISING",
      "obvChangePctOfVolume": 44.44
    }
  ],
  "errors": []
}
```

A period that couldn't be analyzed appears as `{symbol, period, sessions, status, note}`. Errors carry only `symbol` and `message`.

## Caching

- **Policy:** `EndOfDayPolicy` (expires at the next 00:00 America/New_York).
- **What is cached:** the raw daily close and volume rows per symbol, under `mi:technical_daily_volume:v1:{SYMBOL}:{WINDOW_DAYS}:{AS_OF}`.
- **Per request:** the analysis and both views are computed fresh, so switching `view` never calls FMP again.
- **Window and key:** the fetch window depends on the longest period plus `baselineDays`, so different combinations can use different keys.
