# Build: Redis response cache for SDK services (v1)

## Goal
Cache provider-backed service results in Redis, keyed per item (symbol, sector, …), so one batch request warms the cache for later single-item requests. Applies to every SDK service that fetches market data; each service has its own expiry policy.

Example: `GET /api/v1/calculation/stop-loss?symbols=AAPL,NVDA,IBM` stores three entries. A later `?symbols=AAPL` is served from the cache without calling the provider.

## Flow (per request)
1. Normalize the items (reuse `normalize_symbols` in `services/batch_result_handler.py`).
2. Build one key per item: `mi:{service}:{schema_version}:{ITEM}:{params}`. `params` = every argument that changes the result, normalized and sorted (e.g. `mi:stop_loss:v1:AAPL:MEDIUM,SHORT`). Bump `schema_version` when the cached shape changes.
3. `MGET` all keys in one round trip.
4. Compute only the misses with the service's existing per-item step, then write each **successful** result with `SET key value EXAT <expiry>` in one pipeline (MSET has no expiry option). The expiry comes from the service's policy. Never cache per-item errors.
5. Build the response (data, errors, summary) exactly as today. Cached and live results must be indistinguishable to the caller.

Reference implementation: `CalculationService.get_stop_loss` (`src/mi_sdk/services/calculation_service.py`); wrap its per-symbol `calculate(symbol)` step. Implement this service first, then roll out to the others in the policy table.

## Expiry policies
Keys expire at an absolute time (`EXAT`), computed by each service's policy.

**Market window:** 09:29 → that day's close, America/New_York, on NYSE trading days. 09:29 is one minute before the open, so overnight keys expire before the bell. Trading days, holidays and early closes (13:00 half-days) come from `exchange_calendars` (`XNYS`). Outside the window (after the close, weekends, holidays) a key is held until the next trading day's 09:29.

Clock-based policies (end of day, midday) use America/New_York time and ignore the market calendar.

| Service (`POLICIES` key) | Route(s) | Policy | Market window | After close, weekends, holidays |
|---|---|---|---|---|
| `AnalystService` | `analyst/consensus`, `analyst/targets` | `EndOfDayPolicy()` | Expires at the next 00:00 | Expires at the next 00:00 |
| `CalculationService.get_stop_loss` | `calculation/stop-loss` | `RollingPolicy(90)` | Expires 90 s after it's written | Held until next trading day 09:29 |
| `CalculationService.get_risk_reward` | `calculation/risk-reward` | `RollingPolicy(90)` | Expires 90 s after it's written | Held until next trading day 09:29 |
| `CompanyService.get_profile` | `company/profile` | `RollingPolicy(300)` | Expires 300 s after it's written | Held until next trading day 09:29 |
| `CompanyService.get_summary` | `company/summary` | `RollingPolicy(90)` | Expires 90 s after it's written | Held until next trading day 09:29 |
| `CompanyService.get_price_quote` | `company/price-quote` | `RollingPolicy(30)` | Expires 30 s after it's written | Held until next trading day 09:29 |
| `SectorSummaryService` | `sector/summary`, `sector/leadership` | `MiddayThenEndOfDayPolicy()` | Written before 12:00 → expires 12:00; else next 00:00 | Same rule |
| `EarningsService.get_quarterly_earnings_growth` | `earnings/quarterly` | `EndOfDayPolicy()` | Expires at the next 00:00 | Expires at the next 00:00 |
| `EarningsService.get_yoy_growth_score` | `earnings/yoy-growth-score` | `EndOfDayPolicy()` | Expires at the next 00:00 | Expires at the next 00:00 |
| `EarningsService.get_actual_vs_estimates` | `earnings/actual-vs-estimates` | `FixedPolicy(ttl_seconds=3600)` | Expires 1 hour after writing | Expires 1 hour after writing |
| `EarningsService.get_surprise_summary` | `earnings/surprise-summary` | `EndOfDayPolicy()` | Expires at the next 00:00 | Expires at the next 00:00 |
| `TechnicalService.get_relative_strength` | `technical/relative-strength` | `EndOfDayPolicy()` | Expires at the next 00:00 | Expires at the next 00:00 |
| `TechnicalService.get_volume_analysis` | `technical/volume-analysis` | `EndOfDayPolicy()` | Expires at the next 00:00 | Expires at the next 00:00 |
| `TechnicalService.get_rsi` | `technical/rsi` | `EndOfDayPolicy()` | Expires at the next 00:00 | Expires at the next 00:00 |

Sector summary is cached per ETF symbol (and SPY) + period + as-of date (`mi:sector_summary:v1:{SYMBOL}:{PERIOD}:{DATE}`); ranking runs on every request, so leadership reuses the same keys.

Policies:
- `RollingPolicy(ttl_seconds, jitter_seconds=5)`: in the window → `now + ttl`; outside → next trading day 09:29.
- `ScheduledPolicy(times, jitter_seconds=30)`: the next listed time of day on a trading day, strictly after `now`. Keep jitter < 60 s so the 09:29 expiry still lands before the open.
- `FixedPolicy(ttl_seconds)`: `now + ttl`, ignores the calendar (not in the registry today).
- `EndOfDayPolicy(jitter_seconds=30)`: the next 00:00 America/New_York, every day; ignores the calendar.
- `MiddayThenEndOfDayPolicy(midday=12:00, jitter_seconds=30)`: written before `midday` → `midday` today; otherwise the next 00:00.
- Random jitter `0..jitter_seconds` is added to every expiry so keys cached overnight don't all expire at the same second.
- Adding a service = one entry in `POLICIES` (`cache/policies.py`).

Expected behavior on a trading day:
- Stop-loss / Company: written 09:28:50 → expires 09:29. Written 09:29:30 → +90 s. Written 15:59:30 → ~16:01; the next read fetches closing values and holds them until the next trading day's 09:29. Written 16:05 → next trading day's 09:29 (skips weekends and holidays). Half-day, written 13:05 → next trading day's 09:29.
- Analyst: written any time → the next 00:00 (e.g. 10:00 Wednesday → Thursday 00:00).
- Sector: written 08:00 or 10:30 → 12:00 the same day. Written 12:00 or 15:00 → the next 00:00.

Status (v1 build): stop-loss, Company and Analyst are cached. Sector summary/leadership are not: their results rank sectors against each other and SPY, so they need their own design (e.g. cache per-symbol price history at the adapter level).

Deferred: a 09:29 (and 12:00) warm-up job that pre-writes keys. It needs a symbol list; jitter covers the refetch spike for now.

## Design
### SDK (`src/mi_sdk/`)
- `interfaces/cache.py`: `Cache` Protocol — `async get_many(keys) -> dict[str, str]`, `async set_many(items: dict[str, str], expire_at: int) -> None` (Unix seconds; pipeline of `SET … EXAT`).
- `cache/switch.py`: `CacheSwitch` — in-memory `enabled` flag with `enable()`, `disable()`, `status()`.
- `cache/redis_cache.py`: `RedisCache(client, switch)`. If the switch is off → miss / no-op. On any Redis error or timeout → log, treat as a miss, never fail the request (fail open). Short socket timeout.
- `cache/null_cache.py`: `NullCache` (default for the CLI and tests when no Redis).
- `cache/calendar.py`: `MarketCalendar` wrapping `exchange_calendars` `XNYS` (built once at startup): `is_trading_day(date)`, `close_time(date)`, `in_market_window(now)`, `next_scheduled(now, times)`.
- `cache/policies.py`: `RollingPolicy`, `ScheduledPolicy`, `FixedPolicy` (frozen dataclasses with `expires_at(now, calendar) -> datetime`), the `POLICIES` registry, and `expiry_ts(policy, now, calendar) -> int` (adds jitter).
- `cache/helper.py`: `cached_items(cache, policy, keys_by_item, compute_missing, *, clock) -> dict[item, result]`. One `MGET`, compute misses, one `set_many` of successes only; fails open. `clock` is injectable for tests.
- Services accept an optional `cache: Cache | None`; `ServiceFactory` passes `RedisCache` or `NullCache`.
- Serialize values as JSON with an encoder that writes Decimals as strings and timestamps as ISO-8601 UTC (`.claude/rules/market-data.md`).

**Not this:** no method-level `@cached` decorator (it keys whole calls, not per item, and would cache errors), no module-level sync `redis.Redis()` client, no `fastapi-cache2` (URL-keyed).

### Dependencies
- Add `exchange_calendars` (`uv add exchange_calendars`; pulls in pandas).
- Remove `fastapi-cache2[redis]` from `pyproject.toml` (installed, unused).

### API (`src/mi_api/`)
- Settings: `CACHE_ENABLED: bool = false` (initial switch state), `ADMIN_API_KEY: SecretStr | None`. Production validation: `ADMIN_API_KEY` ≥ 32 chars. Add placeholders to `.env.example`.
- Lifespan: create one `CacheSwitch` from `CACHE_ENABLED` and a `RedisCache` around the existing `app.state.redis` client (one connection); hand them to the factory via the DI providers.
- `security/admin.py`: `require_admin` dependency — compare the `X-Admin-Key` header with `secrets.compare_digest`. If `ADMIN_API_KEY` is unset → 503 "admin disabled"; wrong or missing key → 401.
- `routers/admin.py` (prefix `/admin`, all routes depend on `require_admin`, hidden from OpenAPI in production):
  - `GET /admin/cache` → `{enabled, redis_configured}`
  - `PUT /admin/cache` body `{"enabled": bool}` → new status; log the change with the request ID.
- Register in `build_api_router()`; schemas in `schemas/admin.py`.

## Admin switch
- The flag starts from `CACHE_ENABLED` in `.env` and lives in server memory; services read it on every call (no polling).
- Before Redis maintenance: `PUT /admin/cache {"enabled": false}`; re-enable afterwards. A restart resets the flag to `CACHE_ENABLED`.
- The flag is per process. Correct for the current single uvicorn process; if `WORKERS > 1` or multiple replicas are added, move the flag to Postgres (not Redis).

## Tests
- SDK (fake cache, mocked adapter): full hit skips the adapter; partial hit computes only the misses; errors are not cached; switch off bypasses the cache; Redis exception falls back to live; key includes sorted params.
- Expiry policies (pinned clock, jitter = 0): every example under "Expected behavior", plus Friday after close → Monday 09:29, the day before a holiday, a 13:00 half-day, and a DST change week. `ScheduledPolicy` jitter stays under 60 s.
- API: admin 401 / 503 / toggle; stop-loss honors the switch.
- **Live round-trip test** (`@pytest.mark.live`, excluded by default via `-m "not live"` in pytest config; run with `uv run pytest -m live`): needs the dev stack and `MARKET_FMP_API_KEY`. Make one live stop-loss request for one symbol, confirm the key is in Redis, make the same request again, and assert the second (cached) response equals the first.
- Then: `uv run pytest --no-cov -q`, `uv run ruff check src tests`, `uv run mypy`.

## Docs to update in the same change
- `.claude/rules/caching.md` (conventions) and `.claude/rules/fastapi.md` (admin route).
- CLAUDE.md Commands: add `uv run pytest -m live`.
