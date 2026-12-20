# Earnings estimates: actual vs. estimated EPS and revenue

## Context
The user wants a new route that compares actual EPS and revenue against analyst estimates. It is built on FMP `GET /stable/earnings?symbol=X&limit=N`, which returns one symbol's report rows (newest first) with `date`, `epsActual`, `epsEstimated`, `revenueActual`, `revenueEstimated` and `lastUpdated`. Future rows have null actuals.

The provider handles one symbol per call; the API takes 1–10 symbols, fetched in parallel through `collect_batch`.

- `/earnings/estimates?symbols=NVDA,IBM&period=upcoming` returns the next scheduled report.
- `/earnings/estimates?symbols=NVDA,IBM&period=quarter&limit=2` returns the last 2 reported quarters.

User decisions:
- `upcoming` returns the **next report only**.
- Each quarter carries **diff, surprise and status** fields.
- `period=quarter`: limit **defaults to 4**, allowed range **1–40**.
- `period` **defaults to `upcoming`**.
- Passing `limit` with `period=upcoming` returns 400.

## Provider: `src/mi_sdk/providers/fmp/fmp_earnings.py`
- New method `get_earnings_reports(symbol, limit=50)`. It validates the symbol and requires limit to be 1–100, then calls `self._request("earnings", {"symbol", "limit"})`. It reuses the existing `_validate_symbol`, `_request` and error mapping.
- Add the method to the `EarningsAdapter` Protocol in `src/mi_sdk/interfaces/adapters.py`.
- Runner `fmp_earnings_run.py`: add a `METHODS` entry, an interactive prompt (`NVDA`, limit `50`), argument parsing (per-method defaults) and a header comment.
- Tests in `tests/test_fmp_earnings.py` (mocked httpx): success, empty response, HTTP error, transport error, bad limit.

## SDK: `src/mi_sdk/services/earnings_service.py`
**`get_earnings_estimates(symbols, period="upcoming", limit=None)`**
- `period` must be `upcoming` or `quarter`; anything else is BAD_REQUEST.
- With `upcoming`, a non-None `limit` is BAD_REQUEST ("limit requires period=quarter").
- With `quarter`, `limit` defaults to 4 and must be 1–40 (reuse `_parse_limit`).
- **Fetching:** one provider call per symbol with a fixed `PROVIDER_ESTIMATE_LIMIT = 50` (40 reported quarters plus room for the future rows FMP lists first). It is cached under one key per symbol, `make_key("earnings_estimates","v1",SYM)`, so the `upcoming` and `quarter` requests for a symbol share one fetch.
  - Rows are validated and sorted the way `_rows` does it. Generalize `_rows` to take an adapter call, or add a sibling helper.
  - An empty payload raises SYMBOL_NOT_FOUND.
- **Selection** ("today" = today's date in America/New_York, from an injectable clock for tests):
  - Reported rows have `epsActual` or `revenueActual` not null. `quarter` returns the newest `limit` of them.
  - Upcoming rows have both actuals null and `date >= today`. `upcoming` returns the earliest one.
  - A symbol with no upcoming row becomes a per-item error: `MarketDataError("No upcoming earnings for X", "SYMBOL_NOT_FOUND")`. It appears in `errors[]` and the rest of the batch still succeeds.
- **Per-quarter record:**
  - Fields: `date`, `epsActual`, `epsEstimated`, `epsDiff`, `epsSurprise`, `epsStatus`, `revenueActual`, `revenueEstimated`, `revenueDiff`, `revenueSurprise`, `revenueStatus`, `overallStatus`, `lastUpdated`.
  - Values: EPS and revenue as `Decimal` from `Decimal(str(v))`. Diff = actual − estimated. Surprise = diff / |estimated| as a ratio quantized to 4 places half-up (same convention as the growth ratios), or None when the estimate is 0 or missing.
  - Status: `beat`, `miss`, `meet`, or `pending` (either side missing).
  - `overallStatus`: `doubleBeat`, `doubleMiss`, `split`, or `pending`.
  - These go in a new pure module `src/mi_sdk/services/earnings_estimates.py` (`evaluate_metric`, `overall_status`, `estimate_record`).
- **Response:** `{"estimates": [{symbol, period, limit (None for upcoming), quarters: [...]}], "errors", "summary"}`.
- **Policy** in `cache/policies.py`: `"EarningsService.get_earnings_estimates": FixedPolicy(ttl_seconds=3600)`. With a one-hour TTL, the actuals show up within about an hour of a release, including after-hours releases, which EndOfDay or Rolling would hold until midnight or the next open. Add a row to `.claude/rules/caching.md`.

## API
- `src/mi_api/dependencies/earnings.py`: `EstimatesPeriodQuery` (str, default `"upcoming"`, allowed `upcoming|quarter`) and an optional `EstimatesLimitQuery` (`str | None`). Invalid values raise `APIError("INVALID_QUERY_PARAMETER", …, 400, parameter=..., allowed_values=...)`. Reuse `parse_limit` and `get_earnings_service`.
- `src/mi_api/routers/earnings.py`: `GET /earnings/estimates`, with `response_model=EarningsEstimatesResponse`, calling `service.get_earnings_estimates(...)`.
- `src/mi_api/schemas/earnings.py`: `EarningsEstimateQuarter`, `EarningsEstimates`, `EarningsEstimatesResponse`, all on the camelCase `EarningsModel` base. Decimals serialize as JSON strings; status values are Literals.

## Tests
- `tests/sdk/test_earnings_estimates.py` covers the pure logic:
  - beat, miss, meet, pending;
  - a negative estimate (surprise sign uses |estimate|);
  - estimate of 0 → surprise None;
  - all the overall statuses.
- `tests/sdk/test_earnings_service.py`:
  - `upcoming` picks the earliest future row and skips past rows that have null actuals;
  - `quarter` defaults to 4 and slices `limit`;
  - limit with upcoming → BAD_REQUEST, plus a bad period and limit values 0 and 41;
  - no upcoming row → per-item error;
  - the provider is called with 50.
- `tests/sdk/test_cache.py`: `upcoming` followed by `quarter` for the same symbol → one provider fetch; the FixedPolicy expiry.
- `tests/api/test_earnings.py`:
  - defaults (`period=upcoming`, `limit=None`); `period=quarter&limit=2` is passed through;
  - `limit` with `upcoming` → 400; a bad period → 400;
  - string decimals in the JSON; 503/504 mapping;
  - OpenAPI params and defaults.

## Verification
- `uv run pytest --no-cov -q`; ruff format/check on the changed files only; mypy on the earnings files.
- Optionally run the live runner via `/fmp-adapter-run earnings get_earnings_reports NVDA` (I'll ask first) to confirm the row shape.
- Dev stack curls (these hit FMP):
  - `/api/v1/earnings/estimates?symbols=NVDA,IBM`: one upcoming quarter each, actuals null, status `pending`.
  - `/api/v1/earnings/estimates?symbols=NVDA,IBM&period=quarter&limit=2`: 2 reported quarters with diff, surprise and status.
  - `...&period=upcoming&limit=2` → 400.
- Nothing is committed.
