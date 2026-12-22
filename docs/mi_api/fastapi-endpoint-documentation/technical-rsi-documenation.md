# Technical: RSI (Relative Strength Index)

Wilder's RSI per stock, from daily closes of **completed** sessions. Each stock also gets:
- the previous session's RSI and the trend from it
- a momentum zone
- overbought / oversold flags
- the last 10 sessions

```
GET /api/v1/technical/rsi?symbols=NVDA,AUR&periodLength=14&timeframe=1day&view=standard
```

CLI:
```
uv run mi technical rsi -s NVDA,AUR [-n 14] [--view llm] [--json]
```

## Parameters

| Parameter | Values | Default | Invalid |
|---|---|---|---|
| `symbols` | 1–10 comma-separated tickers | required | 400 |
| `periodLength` | integer 2–50 (daily sessions) | `14` | 400 `INVALID_QUERY_PARAMETER` |
| `timeframe` | `1day` (also `1d` or `1`); daily only | `1day` | 400 with `allowedValues: ["1day"]` |
| `view` | `standard`, `llm` | `standard` | 422 |

## Data

- **Source:** FMP `historical-price-eod/dividend-adjusted` (`FMPTechnicalAdapter.get_adjusted_prices`), the same data relative strength uses. FMP's own `technical-indicators/rsi` endpoint is **not** called: RSI is computed in the SDK, so every `periodLength` runs off one fetch per symbol per day.
- **Dividend-adjusted closes:** an ex-dividend day doesn't count as a loss.
- **Fixed window:** 392 calendar days (about 252 sessions) whatever the period, so Wilder smoothing is fully warmed up and values match charting tools.
- **Completed sessions only:** before 16:15 ET the latest bar used is the previous session; at or after 16:15 ET today's bar is included. The response's `asOfDate` is that cutoff date and `date` is the last session actually used. RSI therefore never reflects a partial, still-forming day, and it stays the same all day until the close.

## Formula (Wilder)

1. Changes: `change_t = close_t − close_(t−1)`; a gain is `max(change, 0)` and a loss is `max(−change, 0)`.
2. Seed: the first average gain and loss are the simple means of the first `n` gains and losses.
3. Smoothing: `avg_t = (avg_(t−1) × (n − 1) + value_t) / n`.
4. `RSI = 100 − 100 / (1 + avg_gain / avg_loss)`.
   - When avg_loss = 0, RSI is 100.
   - When both averages are 0 (a flat series), RSI is undefined and the status is `not_meaningful`.

Tests check the code against Wilder's published 14-period example: 70.53, 66.32, 66.55, 69.41, 66.36, 57.97.

## Classifications

The thresholds are constants in `mi_sdk/services/rsi_calculations.py`.

| RSI | `zone` | Meaning |
|---|---|---|
| > 70 | `OVERBOUGHT` | Strong advance that may be stretched |
| 60 – 70 | `STRONG_BULLISH` | Strong bullish momentum |
| 50 – 60 | `MODERATE_BULLISH` | Moderate bullish momentum |
| 40 – 50 | `MODERATE_BEARISH` | Moderate bearish momentum |
| 30 – 40 | `STRONG_BEARISH` | Strong bearish momentum |
| < 30 | `OVERSOLD` | Strong decline that may be stretched |

- **Zone bounds:** upper bounds are inclusive, so exactly 70 is `STRONG_BULLISH`, 60 is `MODERATE_BULLISH` and 30 is `STRONG_BEARISH`.
- **Other fields:**
  - `momentum`: `BULLISH` when RSI ≥ 50, else `BEARISH`
  - `overbought`: RSI > 70
  - `oversold`: RSI < 30
  - `rsiTrend`: the change vs the previous session's RSI; more than +1 point is `RISING`, below −1 is `FALLING`, else `FLAT`
- **Caution:** the zones are interpretive thresholds, not guaranteed reversal signals.

## Status

| `status` | Meaning |
|---|---|
| `ok` | RSI computed |
| `insufficient_history` | fewer than `periodLength + 2` completed sessions |
| `not_meaningful` | flat prices, so RSI is undefined |

Metrics are null unless the status is `ok`. A symbol with no data at all (unknown ticker, provider error) is listed in `errors`, and the others still return.

## Views

### `view=standard`

```json
{
  "asOfDate": "2026-12-18",
  "periodLength": 14,
  "timeframe": "1day",
  "rsi": [
    {
      "symbol": "NVDA",
      "status": "ok",
      "date": "2026-12-18",
      "close": "178.45",
      "rsi": 62.45,
      "previousRsi": 58.2,
      "rsiChange": 4.25,
      "rsiTrend": "RISING",
      "zone": "STRONG_BULLISH",
      "momentum": "BULLISH",
      "overbought": false,
      "oversold": false,
      "history": [{ "date": "2026-12-05", "close": "171.10", "rsi": 55.12 }, "… 10 sessions"]
    }
  ],
  "errors": [],
  "summary": { "requested": 1, "successful": 1, "failed": 0 }
}
```

### `view=llm`

Analysis first. Each stock gets a one-line `interpretation` and the classifications, plus `rsi5SessionsAgo` for a little more context than one session. `definitions` explains the zones and thresholds once. Closes, `history` and batch counts are dropped.

```json
{
  "view": "llm",
  "asOfDate": "2026-12-18",
  "periodLength": 14,
  "timeframe": "1day",
  "definitions": { "rsi": "…", "zones": { "OVERBOUGHT": "…" }, "momentum": "…", "overbought": "…", "rsiTrend": "…", "caution": "…" },
  "stocks": [
    {
      "symbol": "NVDA",
      "rsi": 62.45,
      "previousRsi": 58.2,
      "rsiTrend": "RISING",
      "momentum": "BULLISH",
      "zone": "STRONG_BULLISH",
      "overbought": false,
      "oversold": false,
      "interpretation": "RSI(14) 62.45, up from 58.20: strong bullish momentum; neither overbought nor oversold.",
      "rsi5SessionsAgo": 57.1,
      "date": "2026-12-18"
    }
  ],
  "errors": []
}
```

A stock that couldn't be computed appears as `{symbol, status, note}`.

## Caching

- **Policy:** `EndOfDayPolicy` (expires at the next 00:00 America/New_York).
- **What is cached:** dividend-adjusted closes of completed sessions per symbol, under `mi:technical_rsi_closes:v1:{SYMBOL}:392:{CUTOFF}`.
- **Per request:** RSI, the classifications and both views are computed fresh, so changing `periodLength` or `view` never calls FMP again.
- **Fetches per day:** the cutoff date changes at 16:15 ET, so a symbol is fetched at most twice a day, once before and once after the close.
- **Separate from relative strength:** its own namespace keeps a partial intraday bar cached by `/technical/relative-strength` out of an after-close RSI.
