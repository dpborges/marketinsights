---
paths:
  - "src/mi_api/**"
  - "tests/api/**"
---
## FastAPI layer (src/mi_api)
Thin HTTP delivery over the SDK. Never put business logic, provider calls, ORM queries, migrations or CLI behavior here.

### Structure
- `main.py`: `create_app(settings=None)` factory (middleware, routers, lifespan, exception handlers) + module-level `app` for ASGI. Tests build via `create_app()` with test settings.
- `config/settings.py`: `APISettings` (Pydantic); source of truth for env vars (field `foo_bar` → env `FOO_BAR`). SDK keeps its own `MARKET_*` vars.
- `routers/`: one module per domain + `health.py` (unprefixed) and `system.py`; versioned routes mount under `settings.api_v1_prefix` (`/api/v1`).
- `schemas/`: public request/response models; every route declares `response_model`.
- `dependencies/`: settings, DB engine/session (`database.py`), one service provider per domain.
- `middleware/request_context.py`: request IDs + access log. `observability/logging.py`: structlog config.
- `errors.py`: public error contract + generic handlers. `exception_handlers.py`: `MarketDataError` → HTTP.
- `security/admin.py`: `require_admin` (`X-Admin-Key` vs `ADMIN_API_KEY`, constant-time; unset → 503, wrong → 401). Other auth still to come.
- `routers/admin.py`: `GET`/`PUT /api/v1/admin/cache` toggles the in-memory `CacheSwitch` on `app.state` (see `.claude/rules/caching.md`).

### Rules
- Pydantic v2, `APIRouter`, DI via `Depends`. Routes validate input, call SDK services, return schemas — never SQLAlchemy models.
- DB: one **sync** SQLAlchemy engine (psycopg driver); run blocking calls via `anyio.to_thread`. Don't introduce an async engine.
- DB and Redis are opened/closed in the lifespan and stored on `app.state`, never at import.
- Errors: known failures → stable public error codes; unexpected → log with request ID, return sanitized 500. Never leak stack traces or exception messages.
- Middleware (request order): request context → trusted-host → CORS (only if origins set) → GZip. Starlette runs the last `add_middleware` first, so add in reverse.
- `app.state`: `settings`, `cache_switch` (created in `create_app`), `database`, `redis`, `response_cache` (created in the lifespan; `None` without `REDIS_URL`).
- Health: `/health/live` does no I/O. `/health/ready` checks Postgres only if `DATABASE_URL` is set and Redis only if `REDIS_REQUIRED=true`; otherwise reports `not_configured`.
- New env var: add to `APISettings`, `.env.example` (placeholder only), and production validation if security-relevant. Never commit a populated `.env`.

### Settings validation (fails at construction)
- Any env: `REDIS_REQUIRED=true` without `REDIS_URL`; `API_V1_PREFIX` not starting with `/`.
- `APP_ENV=production`: `DATABASE_URL` missing; `DEBUG` or `ENABLE_DOCS` true; `SECRET_KEY` missing or < 32 chars; `TRUSTED_HOSTS` empty or contains `*`; `CORS_ALLOWED_ORIGINS` contains `*`; `ADMIN_API_KEY` set but < 32 chars.
- CORS credentials are enabled only for explicit origin lists, never with `*`.
