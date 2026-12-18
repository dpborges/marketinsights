---
name: add-stack-method
description: Add a new market-data method across all three layers (FMP provider adapter → SDK service → FastAPI route) with tests at each layer. Use when the user asks to add/expose a new endpoint, data method, or FMP call end to end, or types /add-stack-method <domain> <method> [description] (e.g. /add-stack-method company get_key_metrics "annual key metrics for a symbol").
---

# Add a method across the stack

Arguments (optional): `<domain> <method> [description]`. If missing, ask for the domain (`company`, `analyst`, `sector`, …), method name, FMP endpoint, and the API route shape.

For a brand-new service (new domain logic, settings, cache policy), use `.github/prompt_templates/three-layer-templates/build-service-SERVICENAME-template.md` instead.

Use the **company** domain as the reference implementation at every layer. Read the existing method closest to the new one before writing.

## 1. Provider (adapter)
- Add an `async def` method to `FMP<Domain>Adapter` in `src/mi_sdk/providers/fmp/fmp_<domain>.py`.
- Add the same signature to the domain's Protocol in `src/mi_sdk/interfaces/adapters.py`.
- Raise only `ProviderError` (`providers/common/exceptions.py`) with `provider`, `error_code`, `status_code`, `retryable`; wrap httpx errors with `from None`. Don't copy the legacy `SdkError` pattern from `fmp_adapter.py` / `fmp_analyst.py`.
- Convert at this boundary: prices/money → `Decimal`, vendor timestamps → tz-aware UTC (see `.claude/rules/market-data.md`).
- Never log or print the API key or full request URLs.

## 2. Runner + adapter tests
- Update `fmp_<domain>_run.py`: `METHODS` entry (description + example), interactive prompts with example values, argument-form parsing, and the run-syntax header comment.
- Add tests to `tests/test_fmp_<domain>.py`: mock `httpx.AsyncClient.get` with `AsyncMock`; cover success, empty response, HTTP error, and transport error.
- Offer to run `/fmp-adapter-run <domain> <method> <args>` to check the live response shape (it hits the real FMP API; ask first).

## 3. SDK service
- Add the method to `src/mi_sdk/services/<domain>_service.py`; translate `ProviderError` → `MarketDataError` via `translate_provider_error` (`services/batch_result_handler.py`).
- New service or adapter: wire it in `src/mi_sdk/factory.py` (`create_<domain>_service`).
- If the method fetches provider data, wrap its per-item step with `run_cached` and add a policy to `POLICIES` (`.claude/rules/caching.md`).
- Tests in `tests/sdk/test_<domain>_service.py` with a mocked adapter.

## 4. API
- Schema in `src/mi_api/schemas/<domain>.py` (prices as `Decimal`, serialized as strings).
- Route in `src/mi_api/routers/<domain>.py` with `response_model`; keep it thin.
- Service DI in `src/mi_api/dependencies/<domain>.py`.
- New router module: register it in `build_api_router()` in `src/mi_api/routers/__init__.py`.
- Tests in `tests/api/test_<domain>.py` with the service mocked via dependency overrides; cover success and `MarketDataError` → HTTP mapping.
- Follow `.claude/rules/fastapi.md`.

## 5. Verify
Run and fix until clean, then report results:
- `uv run pytest --no-cov -q`
- `uv run ruff check src tests` and `uv run ruff format src tests`
- `uv run mypy`

If the dev stack is running, `curl` the new route under `localhost:8000/api/v1/...`. Don't commit unless asked.
