---
paths:
  - "src/mi_sdk/services/**"
  - "src/mi_sdk/cache/**"
  - "src/mi_sdk/factory.py"
  - "src/mi_api/**"
---
## Response caching (Redis)
Spec: `.github/prompts/cache/build-redis-cache-v1.md`. Applies to every service that fetches provider data.
- Cache per item (symbol, sector), never per request URL. Key: `mi:{service}:{schema_version}:{ITEM}:{sorted params}`; include every argument that changes the result. Bump `schema_version` when the cached shape changes.
- Use `run_cached(cache, policy, items, key_for, fetch, collect)` (`cache/helper.py`): it hands `collect` (e.g. `collect_batch`) a drop-in per-item `fetch` that reads one `MGET`, computes only misses, then writes successes with `SET … EXAT` in one pipeline. Response building stays unchanged. Never cache per-item errors. No method-level `@cached` decorators.
- Each service (or method) has an expiry policy in `POLICIES` (`cache/policies.py`): `RollingPolicy`, `ScheduledPolicy`, `FixedPolicy`, `EndOfDayPolicy` or `MiddayThenEndOfDayPolicy`. Rolling: TTL inside the market window (09:29 → close on NYSE trading days, `exchange_calendars` XNYS); outside it, keys hold until the next trading day's 09:29. End-of-day / midday policies use America/New_York clock time and ignore the calendar. Add new services here and to the spec's policy table.
- Policies by route:

  | Route | `POLICIES` key | Expiry |
  |---|---|---|
  | `analyst/consensus`, `analyst/targets` | `AnalystService` | `EndOfDayPolicy`: next 00:00 |
  | `calculation/stop-loss` | `CalculationService.get_stop_loss` | `RollingPolicy(90)` |
  | `calculation/risk-reward` | `CalculationService.get_risk_reward` | `RollingPolicy(90)` |
  | `company/profile` | `CompanyService.get_profile` | `RollingPolicy(300)` |
  | `company/summary` | `CompanyService.get_summary` | `RollingPolicy(90)` |
  | `company/price-quote` | `CompanyService.get_price_quote` | `RollingPolicy(30)` |
  | `sector/summary`, `sector/leadership` | `SectorSummaryService` | `MiddayThenEndOfDayPolicy`: before 12:00 → 12:00, else next 00:00 |
  | `earnings/quarterly` | `EarningsService.get_quarterly_earnings_growth` | `EndOfDayPolicy`: next 00:00 |
  | `earnings/yoy-growth-score` | `EarningsService.get_yoy_growth_score` | `EndOfDayPolicy`: next 00:00 |
  | `earnings/actual-vs-estimates` | `EarningsService.get_actual_vs_estimates` | `FixedPolicy(3600)`: 1 hour, any time (actuals show soon after a release) |
  | `earnings/surprise-summary` | `EarningsService.get_surprise_summary` | `EndOfDayPolicy`: next 00:00 |
  | `technical/relative-strength` | `TechnicalService.get_relative_strength` | `EndOfDayPolicy`: next 00:00 |
  | `technical/volume-analysis` | `TechnicalService.get_volume_analysis` | `EndOfDayPolicy`: next 00:00 |
  | `technical/rsi` | `TechnicalService.get_rsi` | `EndOfDayPolicy`: next 00:00 |
- Fail open: Redis down, slow or switched off → compute live. A cache problem must never fail a request.
- Caching lives in the SDK: services take `cache: ResponseCache | None` (store + calendar + clock) from `ServiceFactory(settings, response_cache=...)`; `None` = no caching (CLI default). The store is the `Cache` Protocol (`interfaces/cache.py`), implemented by `RedisCache`. No Redis calls in routers.
- Cached today: stop-loss, risk-reward, `CompanyService.get_profile`/`get_summary`/`get_price_quote`, `AnalystService.get_consensus`/`get_targets`, `EarningsService` (raw provider rows per symbol + period + provider limit; field selection and scoring run per request; actual-vs-estimates caches one fixed 50-row report fetch per symbol, `mi:earnings_actual_vs_estimates:v1:{SYMBOL}`, shared by every `limit`; surprise-summary caches its computed summary per symbol + limit, `mi:earnings_surprise_summary:v1:{SYMBOL}:{LIMIT}`, built on those rows), sector summary/leadership, and technical relative strength (raw dividend-adjusted closes per symbol, benchmark included, `mi:technical_adj_close:v1:{SYMBOL}:{WINDOW_DAYS}:{AS_OF}`; return/excess/RS math runs per request, so any benchmark and period mix reuses them), technical volume analysis (raw daily close + volume rows from `historical-price-eod/full` per symbol, `mi:technical_daily_volume:v1:{SYMBOL}:{WINDOW_DAYS}:{AS_OF}`; the analysis and both views are computed per request), technical RSI (adjusted closes of completed sessions per symbol, `mi:technical_rsi_closes:v1:{SYMBOL}:392:{CUTOFF}`; the cutoff moves to today at 16:15 ET; RSI for any period runs per request). Sector caches raw prices per ETF symbol (and SPY) + period + as-of date (`mi:sector_summary:v1:{SYMBOL}:{PERIOD}:{DATE}`); ranking runs per request, and leadership reuses the summary's keys.
- The on/off switch is in-memory, per process (`CacheSwitch`), toggled via `PUT /admin/cache` with `X-Admin-Key`.
- New cached service: SDK tests for hit / partial hit / error-not-cached / switch-off / Redis-failure (see `tests/sdk/test_cache.py`). Live round trip: `uv run pytest -m live`.
