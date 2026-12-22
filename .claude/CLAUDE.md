# Market Insights — Claude guide

## Market Data API
FastAPI service that normalizes market data from multiple vendors (FMP, AlphaVantage,Finnhub) behind one REST + WebSocket interface. Implementation started with FMP. Others to be added in future, as needed.  Python 3.12, async throughout

## Environment (Linux / WSL Ubuntu + Docker) — primary
- Repo lives in the Linux filesystem: `~/projects/marketinsights` in the `Ubuntu-24.04` WSL distro. Don't work in the Windows copy via `/mnt/c/...` (running `uv sync` there overwrites its Windows `.venv`).
- Docker Engine runs natively in Ubuntu (`/usr/bin/docker`), not Docker Desktop.
- Host tooling: `uv sync`, then the commands below. `PYTHONUTF8` / `MSYS_NO_PATHCONV` are not needed on Linux; use `./.venv/bin/python`.
- Stack (API + Postgres + Redis) via compose; `.env` must define `POSTGRES_PASSWORD` (see `.env.example`):
  - Dev, hot reload: `docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build -d`
  - Prod-style: `docker compose up --build -d`
  - Migrations: `docker compose run --rm api alembic upgrade head`
  - Logs / stop: `docker compose logs -f api`, `docker compose down`
  - Check: `curl localhost:8000/health/live`, `curl localhost:8000/health/ready`; docs at http://localhost:8000/docs (also reachable from the Windows browser).
- In containers, compose overrides `DATABASE_URL`/`REDIS_URL` to the service hosts `postgres`/`redis`; the `.env` values use `localhost` for host-side runs.
- `alembic/env.py` prints the full `DATABASE_URL` (with password) — filter that line from any output you show.
- `docker compose run` reads stdin: in scripted runs, add `</dev/null` or it swallows the rest of the script.

## Environment (Windows host) — legacy
- Python 3.10 venv at `.venv` (pyproject `requires-python >=3.10`; ruff/mypy target py310). Managed with `uv`.
- Imports are rooted at `src/` (`mi_sdk`, `mi_api`, `db`). Run modules with `PYTHONPATH=src` (Git Bash) or `$env:PYTHONPATH='src'` (PowerShell).
- Config comes from `.env` (see `.env.example`). Provider key: `MARKET_FMP_API_KEY`. Never print, log, or echo the key or full request URLs (they contain `apikey=`).
- Postgres + Redis: `docker compose up -d`; migrations: `alembic upgrade head`.

## Commands
- Run (Linux, dev stack with hot reload): `docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build -d`; confirm with `curl localhost:8000/health/ready`. Stop: `docker compose down`.
- Migrate: `docker compose run --rm api alembic upgrade head </dev/null` (filter the `DATABASE_URL` line from output). Windows host: `alembic upgrade head`.
- Tests (mocked, no network): `uv run pytest` — coverage is on by default; add `--no-cov -q` for quick runs. Async tests use `asyncio_mode=auto`.
- By layer: `uv run pytest tests/api --no-cov -q` (FastAPI), `tests/sdk`, `tests/cli`, `tests/test_fmp_*.py` (adapters)
- Single file: `uv run pytest tests/sdk/test_company_service.py --no-cov -q`
- Lint/format: `uv run ruff check src tests`, `uv run ruff format src tests`
- Type-check: `uv run mypy`
- Live tests (excluded by default; need the dev stack, `MARKET_FMP_API_KEY`, `ADMIN_API_KEY`): `uv run pytest -m live --no-cov -q`
- Run (Windows host, legacy): `PYTHONUTF8=1 MSYS_NO_PATHCONV=1 uv run fastapi dev src/mi_api/main.py --host 127.0.0.1 --port 8000` — Claude: run in background; check http://127.0.0.1:8000/docs to confirm it's up. `PYTHONUTF8=1` is required in non-console shells: the fastapi CLI prints an emoji that crashes on Windows cp1252 with `UnicodeEncodeError`.
- CLI (Linux): `uv run mi --help` — `mi sector ...`, `mi technical relative-strength --symbols NVDA,MSFT`. Entry point `src/mi_sdk/cli/main.py` (`[project.scripts]`; the project is installed editable by `uv sync`).
- Sector CLI (Windows, legacy): `PYTHONPATH=src ./.venv/Scripts/python.exe -m mi_sdk.cli.sector_service_cli --help`

## Layout (three layers: API → SDK → Provider)
- `src/mi_api/` FastAPI: `main.py` (`create_app` factory), `routers/` (thin), `schemas/` (Pydantic), `dependencies/` (service DI), `exception_handlers.py`, `config/settings.py`.
- `src/mi_sdk/` SDK: `services/` (domain logic), `factory.py` (`ServiceFactory` builds services + adapters), `interfaces/adapters.py` (Protocols each adapter satisfies), `domain/`, `config/`.
- `src/mi_sdk/providers/fmp/` adapters `fmp_<domain>.py` (company, earnings, analyst, technical; legacy `fmp_adapter.py`) + manual runners `fmp_<domain>_run.py`. All build clients with `fmp_async_client` (`metered_client.py`) so calls reach the FMP rate log.
- Domains: calculation = maths for decisions/risk (stop-loss, risk-reward); technical = price-history and comparative performance (relative strength, volume analysis, RSI). See `docs/mi_api/fastapi-endpoint-documentation/api-highlevel-documentation.md`.
- `tests/` → `test_fmp_*.py` (adapter, httpx mocked), `sdk/`, `api/`, `cli/`.
- `.github/prompt_templates/` + `.github/prompts/` are the user's prompt library; when asked to "run" a prompt file, follow it as a spec.

## Adding a method across the stack
Use the `/add-stack-method` skill (provider → runner + tests → SDK → API → checks).

## Exceptions (canonical pattern)
Follow `.github/prompts/exception_management/exception_management.md`:
- Adapters raise only `ProviderError` (`providers/common/exceptions.py`) with `provider`, `error_code`, `status_code`, `retryable`; wrap httpx errors, use `from None`.
- SDK services translate to `MarketDataError` (`services/exceptions.py`) via `translate_provider_error` in `services/batch_result_handler.py`.
- API maps `MarketDataError` to HTTP in `mi_api/exception_handlers.py`.
- Legacy: `fmp_adapter.py` and `fmp_analyst.py` still raise `domain/exceptions.py` `SdkError` subclasses. Don't copy that into new code; don't migrate unless asked.

## FMP adapter manual runners
Every `fmp_<domain>.py` has a `fmp_<domain>_run.py`. When you add or change a public adapter method, update its runner in the same change: the `METHODS` dict (name → description with an example), the interactive prompts with example values, the argument-form parsing, and the run-syntax header comment (PowerShell and Git Bash). Output goes to stdout as JSON. To run one and capture output, use the `/fmp-adapter-run` skill. Runners hit the live FMP API — never run them from tests.

## Conventions
- Async end to end for I/O (`httpx.AsyncClient`); pure calculations stay sync.
- Mock `httpx.AsyncClient.get` with `AsyncMock` in adapter tests; mock adapters/services in SDK/API tests. No live calls in pytest.
- Files named `*-DEL.md` / `*-DELETE.py` are pending deletion — ignore them.
