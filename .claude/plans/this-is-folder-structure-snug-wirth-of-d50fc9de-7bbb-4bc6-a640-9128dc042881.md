# Earnings surprise summary: `/earnings/surprise-summary` (built on `get_actual_vs_estimates`)

## Context
The user wants a new route that summarizes the actual-vs-estimates data. For each symbol it computes:
- EPS surprise %
- revenue surprise %
- consecutive quarterly EPS beats
- consecutive quarterly revenue beats

Query: `symbols` (1–10) and `limit` (default 12, 1–20). Cache with `EndOfDayPolicy`. Keep the metadata `symbol`, `quartersEvaluated` and `asOfDate`, camelCase per namingstandards.md.

User decisions:
- **Reuse the SDK:** a new `EarningsService.get_surprise_summary` calls `get_actual_vs_estimates` and computes the metrics from its quarters. The computed summary is cached with `EndOfDayPolicy`; the rows underneath keep their own 1-hour cache.
- Surprise % is given as the **latest quarter plus the average** over the quarters evaluated.
- Surprise % is a **percent rounded half-up to 2 places** (`"7.63"` = +7.63%), computed as `(actual − estimated) / |estimated| × 100`.
- `asOfDate` is the **newest reported quarter's date**.
- A **boolean capped flag** is set when a streak runs through every quarter evaluated.

Conventions from the user's notes:
- `get_actual_vs_estimates` already filters to reported quarters and sorts them newest first.
- A beat is strictly `actual > estimated`. An in-line quarter breaks the streak.
- A missing estimate or actual ends the streak; it is not skipped.
- A zero estimate gives a surprise % of `None`.

## Pure logic: `src/mi_sdk/services/earnings_estimates.py`
These functions work on the quarter records that `get_actual_vs_estimates` returns (`estimate_record` output, Decimal actuals and estimates). Add:
- `surprise_pct(actual, estimated) -> Decimal | None`: `(actual − estimated) / |estimated| × 100`, kept unrounded internally. `None` if either side is missing or the estimate is 0.
- `beat_streak(quarters, actual_key, estimated_key) -> int`: counts from the newest quarter while `actual > estimated`. It stops at the first miss, in-line quarter or missing value.
- `surprise_summary(quarters) -> dict` returns:
  - `quartersEvaluated`, `asOfDate` (`quarters[0]["date"]`);
  - `latestEpsSurprisePct`, `latestRevenueSurprisePct`;
  - `averageEpsSurprisePct`, `averageRevenueSurprisePct`: the mean of the unrounded per-quarter values, skipping `None`; `None` if there are none;
  - `consecutiveEpsBeats` and `epsBeatStreakCapped` (`streak == quartersEvaluated`);
  - `consecutiveRevenueBeats` and `revenueBeatStreakCapped`.
  All percentages are rounded half-up to `0.01` only at output.

## SDK: `src/mi_sdk/services/earnings_service.py`
**`get_surprise_summary(symbols, limit=12)`**
- `limit` must be 1–20 (`DEFAULT_SUMMARY_LIMIT = 12`, `MAX_SUMMARY_LIMIT = 20`); anything else is BAD_REQUEST.
- The per-symbol fetch calls `await self.get_actual_vs_estimates(symbol, limit=limit)`. That reuses its validation, its 1-hour row cache and its error translation.
  - If the single-symbol result has an item error, re-raise it as `MarketDataError(message, code, retryable)` so it becomes this batch's item error. Operation-level errors (timeouts and outages) propagate as they already do.
  - No reported quarters raises `MarketDataError("No reported earnings found for X", "SYMBOL_NOT_FOUND")`.
  - Returns `{"symbol", "limit", **surprise_summary(quarters)}`.
- Wrapped in `run_cached(..., POLICIES["EarningsService.get_surprise_summary"], key=make_key("earnings_surprise_summary","v1",SYM,str(limit)), fetch, lambda f: collect_batch(requested, f, "surpriseSummary"))`.
- A cache hit stores Decimals as strings, so the percentage fields are restored to `Decimal` afterwards, as `CompanyService.get_price_quote` does (`company_service.py` ~line 140).
- Policy in `cache/policies.py`: `"EarningsService.get_surprise_summary": EndOfDayPolicy()`.
- Result: `{"surpriseSummary": [...], "errors", "summary"}`. Update the module docstring.

## API
- `src/mi_api/dependencies/earnings.py`: `SummaryLimitQuery` (str, example "12", described as 1–20). Add a `maximum=MAX_LIMIT` parameter to `parse_limit`.
- `src/mi_api/routers/earnings.py`: `GET /earnings/surprise-summary` takes `symbols` and `limit: SummaryLimitQuery = "12"`, then calls `service.get_surprise_summary(symbols, limit=parse_limit(limit, maximum=MAX_SUMMARY_LIMIT))`. Update the module docstring.
- `src/mi_api/schemas/earnings.py`: `EarningsSurpriseSummary` has `symbol`, `limit`, `quarters_evaluated`, `as_of_date`, the four `*_surprise_pct` fields (`Decimal | None`, serialized as strings), two streak ints and two capped bools. `EarningsSurpriseSummaryResponse` has `surprise_summary`, `errors` and `summary`. Both use the camelCase `EarningsModel`.

## Docs
`.claude/rules/caching.md` and `.github/prompts/cache/build-redis-cache-v1.md`: add the policy row for `earnings/surprise-summary` (`EndOfDayPolicy`) and note the summary key `mi:earnings_surprise_summary:v1:{SYMBOL}:{LIMIT}` (computed per symbol and limit, over the 1-hour actual-vs-estimates rows).

## Tests
- `tests/sdk/test_earnings_estimates.py`:
  - `surprise_pct`: beat, miss, negative estimate, zero estimate, missing value;
  - `beat_streak`: stops on a miss, an in-line quarter or a missing estimate;
  - `surprise_summary`: rounding, averages that skip `None`, capped flags, `asOfDate`, fewer quarters than `limit`.
- `tests/sdk/test_earnings_service.py`:
  - default limit 12 → `get_earnings_reports` is called through `get_actual_vs_estimates`, and scheduled rows are excluded;
  - limit 0, 21 and `True` → BAD_REQUEST;
  - no reported quarters or an empty payload → item error; provider outage raises.
- `tests/sdk/test_cache.py`:
  - the registry has the new key with `EndOfDayPolicy`;
  - a second call for the same symbol and limit makes no provider fetch and returns Decimals;
  - a different limit is a new summary key but reuses the 1-hour row key;
  - expiry is the next midnight.
- `tests/api/test_earnings.py`:
  - `limit=12` is passed through by default; the camelCase keys and string percentages are correct;
  - limit 0/21/"x" → 400;
  - 503/504 mapping;
  - OpenAPI params `{symbols, limit: "12"}`.

## Verification
- `uv run pytest --no-cov -q`; ruff format/check on the changed files; mypy (`MYPYPATH=src`) on the earnings files.
- Dev stack (these calls hit FMP):
  - `curl '/api/v1/earnings/surprise-summary?symbols=NVDA,IBM'`: `quartersEvaluated` 12; `asOfDate` is the latest reported date; latest percentages equal `/actual-vs-estimates?limit=1` surprise ratios × 100.
  - `limit=20` works; `limit=21` → 400.
  - Redis has `mi:earnings_surprise_summary:v1:NVDA:12` with a TTL to midnight, plus `mi:earnings_actual_vs_estimates:v1:NVDA`.
- Nothing is committed.
