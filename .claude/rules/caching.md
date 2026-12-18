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
- Each service has an expiry policy in `POLICIES` (`cache/policies.py`): `RollingPolicy`, `ScheduledPolicy` or `FixedPolicy`. The market window is 09:29 → close on NYSE trading days (`exchange_calendars` XNYS); outside it, keys hold until the next trading day's 09:29. Add new services to the spec's policy table.
- Fail open: Redis down, slow or switched off → compute live. A cache problem must never fail a request.
- Caching lives in the SDK: services take `cache: ResponseCache | None` (store + calendar + clock) from `ServiceFactory(settings, response_cache=...)`; `None` = no caching (CLI default). The store is the `Cache` Protocol (`interfaces/cache.py`), implemented by `RedisCache`. No Redis calls in routers.
- Cached today: stop-loss, risk-reward, `CompanyService.get_profile`/`get_summary`/`get_price_quote`, `AnalystService.get_consensus`/`get_targets`. Not yet: sector summary/leadership (results rank sectors against each other and SPY, so per-item keys don't fit as-is).
- The on/off switch is in-memory, per process (`CacheSwitch`), toggled via `PUT /admin/cache` with `X-Admin-Key`.
- New cached service: SDK tests for hit / partial hit / error-not-cached / switch-off / Redis-failure (see `tests/sdk/test_cache.py`). Live round trip: `uv run pytest -m live`.
