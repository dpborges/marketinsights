# Market Insights API: high-level overview

A short map of every implemented endpoint, grouped by domain. For full request and response schemas, use the interactive docs at `http://localhost:8000/docs` (OpenAPI), the source of truth.

## Overview

- **Base URL:** `http://localhost:8000`. Versioned routes live under `/api/v1` (e.g. `/api/v1/company/profile`). Health checks are unprefixed (`/health/...`).
- **Layers:** a thin FastAPI router validates the query, calls an SDK service (domain logic, caching), and the service calls a provider adapter (FMP today).
- **JSON keys are camelCase** on every response (`riskRewardRatio`, `excessReturnPct`). Enum values keep their own spelling (`SHORT`, `strongBuy`).
- **Batch symbols:** most endpoints take `symbols` as a comma-separated list (`AAPL,NVDA`). Values are trimmed, uppercased and deduplicated, in request order. The limit is 1–10 symbols per request.
- **Partial results:** in a batch, a failing symbol doesn't fail the request. Successful items are returned alongside a per-symbol `errors` list and a `summary` (`requested` / `successful` / `failed`).
- **Errors:** invalid queries return `400` (`422` on the sector routes) with `{"error": {"code": "INVALID_QUERY_PARAMETER", "message": ..., "parameter": ..., "allowedValues": [...]}}`. Provider failures map to `503` (unavailable) or `504` (timeout); auth failures map to `401` or `403`.
- **Caching:** results are cached per item (symbol, sector ETF) in Redis, with an expiry policy per route (listed below). Redis problems never fail a request (fail open). The cache can be switched on or off at runtime through `/api/v1/admin/cache`.

## Domains

| Domain | Prefix | Purpose | Status |
|---|---|---|---|
| company | `/company` | Company reference data and price quotes. | Implemented |
| analyst | `/analyst` | Wall Street analyst ratings and price targets. | Implemented |
| earnings | `/earnings` | Reported financial results: growth, scores, estimates and surprises. | Implemented |
| calculation | `/calculation` | Provides mathematical calculations that support investment decisions and risk management. | Implemented |
| technical | `/technical` | Provides insights derived from historical price, volume, momentum and comparative market performance. | Implemented (relative strength, volume analysis, RSI) |
| sector | `/sector` | SPDR sector ETF performance and leadership vs SPY. | Implemented |
| admin, system, health | `/admin`, `/system`, `/health` | Operations: cache switch, service info, liveness and readiness. | Implemented |

### Calculation vs Technical

- **Calculation:** mathematical calculations that support investment decisions and risk management.
- **Technical:** insights derived from historical price, volume, momentum and comparative market performance.

**Rule of thumb:** if the endpoint *computes a number you act on* (where to put a stop, whether the reward justifies the risk), it belongs in **calculation**. If it *describes how the price has behaved*, over time or against the market, it belongs in **technical**.

| Belongs in calculation | Belongs in technical |
|---|---|
| Stop-loss prices | Relative strength vs the S&P 500 |
| Risk-reward ratio and risk level | Momentum and rate of change |
| Position sizing (future) | Moving averages, trend, volume patterns (future) |

Edge cases:
- **Stop-loss stays in calculation.** It uses ATR, swings and support levels (technical inputs) internally, but its output is a risk-management price.
- **Sector stays its own domain.** It is comparative market performance, so it fits the technical definition, but it is scoped to the 11 SPDR sector ETFs.

## Response views (`view=standard|llm`)

Every data endpoint takes `view` (the shared `ResponseView` enum, `mi_sdk/domain/response_view.py`; the API dependency is `mi_api/dependencies/views.py`):

- **`standard` (default):** the original response, unchanged. Omitting `view` gives the same bytes, so existing clients are unaffected.
- **`llm`:** an analysis-first response for prompts. Every record carries a one-line deterministic `interpretation` followed by the numbers behind it. A `definitions` block explains each metric and threshold once per response. `errors` lists only `symbol` and `message`, and batch `summary` counts are dropped.
- **Unknown value:** 422.

**How it works:**
- The service result (and its cache) is the same for both views: mappers in `mi_sdk/views/` build the LLM view per request from the standard response.
- Switching views never calls FMP again, and no caching policy or key changes.
- LLM numbers are plain JSON numbers rather than Decimal strings, and decimal ratios become percentages. Missing values stay null.

| Route | `view=llm` leads with | Evidence kept | Dropped |
|---|---|---|---|
| `analyst/consensus` | recommendation, `bullishPct` | analyst count, hold/bearish %, counts per rating | — |
| `analyst/targets` | median target, how much analysts disagree | mean, high, low, `dispersionPct` = (high − low) ÷ median | — (upside vs price: use `calculation/risk-reward`) |
| `calculation/stop-loss` | per horizon: stop, downside %, method | support price/strength/touches, ATR and ATR % of price, buffer | ATR timeframe (in definitions) |
| `calculation/risk-reward` | per horizon: ratio, risk level | target (analyst median), stop, upside/downside %, risk, reward | — |
| `company/profile` | name, sector, industry, 2-sentence `businessSummary` | price, market cap, beta, 52-week range and position %, change %, relative volume, dividend yield, country, CEO, employees, IPO date | CIK, ISIN, CUSIP, website, phone, address, image, trading flags |
| `company/summary` | name, sector, industry, price | — | batch summary |
| `company/price-quote` | price, `changePct` = change ÷ previous close | change, volume | batch summary |
| `earnings/quarterly` | latest revenue/EPS growth and whether revenue growth is accelerating | per quarter: `fiscalPeriod` ("Q3 FY2027") and each requested field as `<field>GrowthPct` (**quarter over quarter**) | anchor duplicates |
| `earnings/yoy-growth-score` | band, score, revenue trend | latest quarter date, quarters scored; definitions list every band | — |
| `earnings/surprise-summary` | beat streaks and latest/average surprise | surprise %, streaks with `capped` flags | — |
| `earnings/actual-vs-estimates` | `beats` ("EPS 4 of 4, revenue 4 of 4") | per quarter: EPS actual/estimate, revenue in billions, surprise %, overall status | raw diffs, `lastUpdated` |
| `technical/relative-strength` | `outperformedIn`, excess return per period | return, benchmark return, excess (pp), RS ratio | prices, dates |
| `technical/volume-analysis` | signal and interpretation | relative volume, above-average days, OBV and price trends | raw share counts ([details](technical-volume-analysis.md)) |
| `technical/rsi` | RSI, zone, momentum, overbought/oversold, one-line interpretation | previous RSI and trend, RSI 5 sessions ago | closes, 10-session history ([details](technical-rsi-documenation.md)) |
| `sector/summary` | highlights, how consistently each sector beat SPY | return, excess, "n of N" rank per period | prices, provider, sector codes |
| `sector/leadership` | entry candidates, status and entry decision | 2W/1M/3M ranks and excess returns; definitions for every status | — |

## Endpoints

All paths below are relative to `/api/v1` unless they start with `/health`. Every data route also accepts `view=standard|llm` (see [Response views](#response-views-viewstandardllm)); it is left out of the key-params columns below.

### company

Each endpoint takes `symbols` (1–10).

| Endpoint | Returns | Cache expiry |
|---|---|---|
| `GET /company/profile` | Full company profile, keeping every provider field. | Rolling 300 s in market hours |
| `GET /company/summary` | Symbol, name, price, sector and industry. | Rolling 90 s |
| `GET /company/price-quote` | Symbol, price, change and volume. | Rolling 30 s |

Rolling policies apply from 09:29 ET to the close on NYSE trading days. Outside market hours, entries hold until the next trading day's 09:29.

### analyst

Each endpoint takes `symbols` (1–10).

| Endpoint | Returns | Cache expiry |
|---|---|---|
| `GET /analyst/consensus` | Analyst rating counts (strong buy … strong sell) and the overall recommendation. | Next midnight ET |
| `GET /analyst/targets` | High, low, median and consensus price targets. | Next midnight ET |

### earnings

Each endpoint takes `symbols` (1–10).

| Endpoint | Returns | Key params | Cache expiry |
|---|---|---|---|
| `GET /earnings/quarterly` | Quarterly income-statement growth, by field group. Anchor fields are always included. | `limit` 1–40 (default 4); `fields`: comma-separated groups or `all` (default `headline`) | Next midnight ET |
| `GET /earnings/yoy-growth-score` | Year-over-year growth score (1–10) with its band label and revenue trend. | `limit` 8–40 (default 8) | Next midnight ET |
| `GET /earnings/actual-vs-estimates` | Actual vs estimated EPS and revenue for recent reported quarters. | `limit` 1–40 (default 4) | 1 hour |
| `GET /earnings/surprise-summary` | EPS and revenue surprise % and consecutive beat streaks. | `limit` 1–20 (default 12) | Next midnight ET |
| `GET /earnings/field-groups` | The values `fields` accepts (`headline`, `margins_and_costs`, `opex_drivers`, `profitability_and_tax`, `per_share_and_dilution`, `non_operating_and_adjustments`) and the fields in each. | none | Not cached (static) |

### calculation

| Endpoint | Returns | Key params | Cache expiry |
|---|---|---|---|
| `GET /calculation/stop-loss` | Stop-loss prices per investment horizon, from ATR, swing lows and support levels. | `symbols` 1–10; `horizons` `SHORT`, `MEDIUM`, `LONG` (default `SHORT`) | Rolling 90 s |
| `GET /calculation/risk-reward` | Risk-reward ratio and risk level per horizon: the analyst median price target vs the computed stop-loss and the current price. | same as stop-loss | Rolling 90 s |

### technical

| Endpoint | Returns | Key params | Cache expiry |
|---|---|---|---|
| `GET /technical/relative-strength` | Per symbol and period: dividend-adjusted return, **excess return** (stock % − benchmark %, in percentage points) and **RS ratio** ((1 + stock return) / (1 + benchmark return); above 1 = outperformed), plus the benchmark's own returns. Periods follow the benchmark's trading days; a period a stock has no history for comes back as `status: insufficient_history` with null values. | `symbols` 1–10; `benchmark` one symbol (default `SPY`); `periods`: 1D, 1W, 2W, 1M, 3M, 6M, 1Y, 3Y, 5Y (default `2W,1M,3M,6M,1Y`) | Raw closes per symbol: next midnight ET |
| `GET /technical/volume-analysis` | Per symbol and period: average daily volume vs the `baselineDays` sessions **just before** the period (**relative volume**, above-average days), **On-Balance Volume** trend, price trend, and a combined **volume signal** (e.g. `BULLISH_CONFIRMATION`, `BEARISH_DIVERGENCE`). `view=standard` returns every number; `view=llm` returns an analysis-first record (signal, one-line interpretation, ratios and trends, no raw share counts) plus a one-time `definitions` block. Details: [technical-volume-analysis.md](technical-volume-analysis.md). | `symbols` 1–10; `periods`: 1W, 2W, 1M, 3M, 6M (default `1W,2W,1M`); `baselineDays` 10–200 (default 50); `view` `standard` (default) or `llm` | Raw close + volume rows per symbol: next midnight ET |
| `GET /technical/rsi` | Per symbol: Wilder **RSI** from dividend-adjusted daily closes of **completed** sessions (today's bar counts after 16:15 ET), previous RSI and trend (±1 point), zone (oversold < 30 … overbought > 70), momentum and the last 10 sessions. Computed in the SDK, not by FMP's RSI endpoint. Details: [technical-rsi-documenation.md](technical-rsi-documenation.md). | `symbols` 1–10; `periodLength` 2–50 (default 14); `timeframe` `1day` only (default) | Adjusted closes per symbol + cutoff date: next midnight ET |

The return and excess-return math is shared with `/sector/summary` (`mi_sdk/services/relative_strength.py`). CLI: `uv run mi technical relative-strength --symbols NVDA,MSFT` and `uv run mi technical volume-analysis --symbols NVDA,MSFT [--view llm]` and `uv run mi technical rsi --symbols NVDA,AUR [--view llm]`.

Both technical routes take `view=standard|llm`; see [Response views](#response-views-viewstandardllm).

### sector

| Endpoint | Returns | Key params | Cache expiry |
|---|---|---|---|
| `GET /sector/summary` | Each SPDR sector ETF's return and its relative strength vs SPY (`excessReturnPct`, `outperformedBenchmark`), ranked. | `periods`: 1D, 2W, 1M, 3M, 6M, YTD, 1Y, 3Y, 5Y (default `2W`); `symbols`: XLB, XLC, XLE, XLF, XLI, XLK, XLP, XLRE, XLU, XLV, XLY (default all); `sort_by` `relative_strength` (default) or `performance`; `sort_direction` `desc` (default) or `asc`; `view` `standard` (default) or `llm` | Before 12:00 ET → 12:00; after → next midnight ET |
| `GET /sector/leadership` | Top 3 or 5 sectors ranked by 1M relative strength vs SPY, with an interpretation (e.g. `supportsEntry`). | `periods`: exactly 2W, 1M, 3M (default); `top_n` 3 or 5 (default 5); `view` `standard` (default) or `llm` | Same as summary (reuses its cache) |

### admin

Requires the `X-Admin-Key` header, matching `ADMIN_API_KEY`. Without that setting, admin routes return `503`; a wrong key returns `401`.

| Endpoint | Purpose |
|---|---|
| `GET /admin/cache` | Shows whether the response cache is on and whether Redis is configured. |
| `PUT /admin/cache` | Turns the response cache on or off (`{"enabled": true}`). The switch lives in memory for this process. |

### system and health

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/system/info` | Application name, version and environment. |
| `GET /health/live` | Liveness check, with no I/O. |
| `GET /health/ready` | Readiness check: Postgres if `DATABASE_URL` is set, Redis only if `REDIS_REQUIRED=true`; otherwise reported as `not_configured`. |

## Planned

- More **technical** endpoints (momentum, moving averages) as new `TechnicalService` methods.
- Sector `YTD` currently means the last 252 trading sessions (same as `1Y`); a true year-to-date period is still to be defined, which is why technical doesn't offer `YTD` yet.

## See also

- [fastapi-usage-documentation.md](fastapi-usage-documentation.md): running and calling the API
- [earnings-documenation.md](earnings-documenation.md): earnings endpoints in detail
- [../sdk/stop-loss-service.md](../sdk/stop-loss-service.md): stop-loss method
- [../redis/usage-documentation.md](../redis/usage-documentation.md): response cache
- [../logs/fmp_rate_log.md](../logs/fmp_rate_log.md): FMP call and cache rate log
