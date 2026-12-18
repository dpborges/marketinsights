# Build a new service across the stack: <risk_reward>

/* HOW TO USE
   1. Copy this file to .github/prompts/<domain-folder>/build-<service-name>-v1.md
   2. Fill in every <...> in "Service Config" and write the "Business Logic" section.
   3. In Claude Code: run .github/prompts/<domain-folder>/build-<service-name>-v1.md
   Reference implementation for every layer: stop-loss (CalculationService.get_stop_loss). */

## Step 1: remove comments
Remove every comment delimited by /* and */ (they may span lines) before doing anything else.

## Step 2: check the config
If any <...> placeholder in "Service Config" or "Business Logic" is still unfilled, stop and list them. Don't guess.

## Service Config
<pre>
domain-name:            calculation            /* e.g. calculation, company, analyst */
service-class:          RiskRewardService      /* e.g. CalculationService; new file or existing one */
service-file:           calculation_service.py   /* src/mi_sdk/services/; reuse an existing domain file for small methods */
sdk-method:             get_risk_reward       /* e.g. get_stop_loss */
route:                  GET /api/v1/calculation/risk-reward  /* e.g. GET /api/v1/calculation/stop-loss */
query-params:           1-10 comma separated symbols /* e.g. symbols (1-10, comma-separated), horizons (SHORT|MEDIUM|LONG, default SHORT) */
response-key:           companies               /* list key in the response, e.g. companies */
provider-data:          analyst-targets SDK,calculation-stop-loss SDK, company-summary SDK    /* existing adapter/service calls to reuse, or new FMP endpoint(s) needed */
new-fmp-endpoint:       none   /* only if provider-data needs a new adapter method */
settings:               no          /* tunable parameters? -> pydantic-settings class with an env prefix */
settings-env-prefix:    RISK_REWARD_           /* e.g. STOP_LOSS_ */
cache-policy:           RollingPolicy(90)      /* RollingPolicy(<seconds>) | ScheduledPolicy((PRE_OPEN, time(h, m))) | FixedPolicy(<seconds>) */
cache-key-params:       symbol,medium_price_target,current_price            /* every argument that changes the result, sorted, e.g. horizons */
price-precision:        <rules>             /* Decimal places per field, e.g. prices 2, ratios 4 */
</pre>

## Business Logic
/* Describe the calculation in plain language: inputs, formulas, edge cases, and what
   counts as a per-symbol error vs a request error. Include a worked example if you can. */
<business-logic-description>

## Reference implementation (stop-loss)
Read these before writing; mirror their structure.

| Layer | Stop-loss file | What to copy |
|---|---|---|
| Provider | `src/mi_sdk/providers/fmp/fmp_company.py` (`get_profile`, `get_historical_pricing`) + `fmp_company_run.py` | Adapter method, `ProviderError` only, runner entry |
| SDK settings | `src/mi_sdk/config/stop_loss_settings.py` | `BaseSettings`, env prefix, `Field` bounds |
| SDK domain models | `src/mi_sdk/domain/models/stop_loss.py` | Pydantic models for the per-symbol result |
| SDK pure logic | `src/mi_sdk/services/stop_loss_calculations.py` | Sync, no I/O, unit-testable functions; `calculation_error` helper |
| SDK service | `src/mi_sdk/services/calculation_service.py` | Validate first, per-symbol `calculate()`, `collect_batch`, `run_cached` |
| SDK wiring | `src/mi_sdk/factory.py`, `src/mi_sdk/__init__.py`, `services/__init__.py` | `create_<domain>_service`, pass `response_cache` |
| Cache | `src/mi_sdk/cache/policies.py` (`POLICIES`), `cache/helper.py` (`run_cached`, `make_key`) | Policy entry, key with params + settings hash |
| API schema | `src/mi_api/schemas/calculation.py` | Response = SDK model list + `errors` + `summary` |
| API DI | `src/mi_api/dependencies/calculation.py` | Query validation → 400 `INVALID_QUERY_PARAMETER`, `get_response_cache` |
| API route | `src/mi_api/routers/calculation.py` + `routers/__init__.py` | Thin route, `response_model`, documented 400/503/504 |
| Tests | `tests/test_fmp_company*.py`, `tests/sdk/test_calculation_service.py`, `tests/sdk/test_cache.py`, `tests/api/test_calculation.py`, `tests/live/test_cache_live.py` | See Step 8 |

Known exception: stop-loss returns rounded floats. New services follow `.claude/rules/market-data.md`: prices and money as `Decimal`, serialized as strings; timestamps UTC.

## Step 3: Provider (only if new-fmp-endpoint is not none)
- Add an `async` method to `FMP<Domain>Adapter` and to its Protocol in `src/mi_sdk/interfaces/adapters.py`.
- Raise only `ProviderError` (wrap httpx errors, `from None`). Convert prices to `Decimal` and vendor timestamps to UTC here.
- Update `fmp_<domain>_run.py` (METHODS, prompts, argument parsing, run-syntax header). Never log the API key or full URLs.

## Step 4: SDK business logic
- Settings (if settings = yes): `<ServiceClass>Settings` in `src/mi_sdk/config/`, env prefix `<settings-env-prefix>`, bounded `Field`s.
- Domain models in `src/mi_sdk/domain/models/<domain>.py`: the per-symbol result. `Decimal` for prices, quantized to `price-precision`.
- Pure calculations in `src/mi_sdk/services/<domain>_calculations.py`: sync, no I/O, raise `MarketDataError` via a small helper for per-symbol failures.
- Service method `<sdk-method>` in `<service-file>`:
  1. Validate and normalize all inputs before any I/O (`normalize_symbols` from `services/batch_result_handler.py`; request errors → `MarketDataError(..., "BAD_REQUEST")`).
  2. Define `async def calculate(symbol)` that fetches provider data and returns one JSON-ready dict (`model_dump(mode="json")`).
  3. Return `run_cached(self._cache, POLICIES["<ServiceClass>.<sdk-method>"], requested, key_for, calculate, lambda fetch: collect_batch(requested, fetch, "<response-key>"))`.
  4. If a cache key param affects output order (like horizons), restore request order after `run_cached`.
- Constructor takes `cache: ResponseCache | None = None`; inject clocks (`today=`) for testability.
- Wire `create_<domain>_service` in `factory.py` passing `cache=self.response_cache`; export from `mi_sdk/__init__.py` and `services/__init__.py`.

## Step 5: Cache policy
- Add `"<ServiceClass>.<sdk-method>": <cache-policy>` to `POLICIES` in `src/mi_sdk/cache/policies.py`.
- Key: `make_key("<namespace>", "v1", symbol, <sorted cache-key-params>, <settings hash if settings>)`.
- Add the service to the policy table in `.github/prompts/cache/build-redis-cache-v1.md` and the "Cached today" line in `.claude/rules/caching.md`.
- Never cache per-symbol errors; the helper already fails open.

## Step 6: FastAPI
- Schema in `src/mi_api/schemas/<domain>.py`: `<response-key>: list[<Model>]`, `errors: list[CompanyItemError]`, `summary: BatchSummary`.
- DI in `src/mi_api/dependencies/<domain>.py`: validate every query param (400 `INVALID_QUERY_PARAMETER` with `parameter` and `allowed_values`), then build the service with `ServiceFactory(SDKSettings(), response_cache=cache)` using `Depends(get_response_cache)`.
- Route in `src/mi_api/routers/<domain>.py`: thin, `response_model`, responses 400/503/504 documented, module docstring with an example URL. Register in `build_api_router()` if new.
- Follow `.claude/rules/fastapi.md`.

## Step 7: Docs
- If new settings: add placeholders to `.env.example`.
- Update the CLAUDE.md Layout only if a new top-level module was added.

## Step 8: Tests (no live calls except the marked live test)
- Adapter (if new): `tests/test_fmp_<domain>.py`, `AsyncMock` on `httpx.AsyncClient.get`: success, empty, HTTP error, transport error, Decimal conversion.
- Pure logic: each formula with hand-computed expected values, edge cases, and insufficient data.
- Service (`tests/sdk/test_<domain>_service.py`, mocked dependencies, pinned `today`): worked example from Business Logic, multi-symbol order, per-symbol error isolation, request validation, Decimal precision.
- Cache (in the service test file, in-memory fake cache): full hit skips the provider, partial hit computes only misses, key includes sorted params (+ settings hash), errors not cached, output order restored.
- API (`tests/api/test_<domain>.py`, service mocked via `dependency_overrides`): success shape, 400 per invalid param, item failures → 200 with `errors`, `MarketDataError` → 503/504, OpenAPI entry.
- Live (`tests/live/`, `pytestmark = pytest.mark.live`): extend `test_cache_live.py` or copy it: live request, key in Redis, second request equal to the first.

## Step 9: Verify and report
- `uv run pytest --no-cov -q`, `uv run ruff check <changed files>`, `uv run ruff format <changed files only>`, `uv run mypy` (no new errors in changed files).
- Offer `/fmp-adapter-run` for a new adapter method and `uv run pytest -m live` (both hit FMP; ask first).
- Report: files added/changed per layer, the cache policy and key format, test counts, anything left unfilled or deferred. Don't commit.
