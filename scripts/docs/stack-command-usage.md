# `stack.sh` usage

`scripts/stack.sh` starts, stops and restarts the Market Insights stack with Docker Compose. Run it from any folder; it finds the project root itself.

```bash
scripts/stack.sh <be|fe> <up|down|restart>
```

| Argument | Values | Meaning |
|---|---|---|
| 1st: target | `be` | Backend: API + Postgres + Redis |
|  | `fe` | Frontend: not set up yet (always exits with a message) |
| 2nd: action | `up`, `down`, `restart` | What to do with the target |

## Commands

### `scripts/stack.sh be up`

Starts the backend dev stack (hot reload):

1. Checks that `.env` exists in the project root; stops with an error if not (see `.env.example`).
2. Creates `logs/` if missing. Compose bind-mounts it to `/app/logs` for the FMP rate log; creating it first keeps it owned by you instead of root.
3. Runs `docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build -d`:
   - Builds the API image if code or dependencies changed.
   - Starts all three services: `postgres`, `redis`, then `api` once both report healthy (`depends_on: condition: service_healthy`).
   - Dev override: `src/` and `alembic/` are bind-mounted and uvicorn runs with `--reload`, so code edits apply without a restart.
4. Polls `http://localhost:8000/health/ready` every 2 s for up to 60 s and prints the response, e.g.
   `{"status":"ok",...,"checks":{"postgresql":"ok","redis":"not_configured"}}`.
   `redis: not_configured` only means Redis isn't health-checked (`REDIS_REQUIRED=false`); the cache still uses it.
   If not ready in time it exits with an error. Check `docker compose logs api`.

Running `be up` while the stack is already up is safe: Compose recreates only containers whose image or config changed.

### `scripts/stack.sh be down`

Runs `docker compose -f docker-compose.yml -f docker-compose.dev.yml down`: stops and removes the `api`, `postgres` and `redis` containers and the compose network.

Data is kept: the named volumes `postgres_data` (database) and `redis_data` (cache) are not removed. To wipe them, run `docker compose down -v` by hand.

### `scripts/stack.sh be restart`

Runs `be down` then `be up`. Use it after changing `.env`, `docker-compose*.yml` or the `Dockerfile`, since containers are recreated and pick up the new settings and mounts. (`docker compose restart` would not: it reuses the existing containers with their old environment.)

Code changes under `src/` don't need a restart in the dev stack, because `--reload` picks them up.

### `scripts/stack.sh fe up|down|restart`

No frontend yet: prints `Frontend is not set up yet; nothing to <action>.` and exits with code 1.

## Exit codes

| Code | When |
|---|---|
| 0 | Success |
| 1 | `.env` missing, API not ready within 60 s, a Docker command failed, or `fe` used |
| 2 | Wrong arguments; prints `Usage: stack.sh <be|fe> <up|down|restart>` |

## What it does not do

- **Migrations:** run `docker compose run --rm api alembic upgrade head </dev/null` after `be up` when the schema changed (filter the `DATABASE_URL` line from the output; it contains the password).
- **Prod-style stack:** it always uses the dev override. For prod-style, run `docker compose up --build -d`.
- **Logs:** follow them with `docker compose logs -f api`. The FMP rate log, when `FMP_RATE_LOG_ENABLED=true`, writes one file per UTC day to `logs/fmp_rate/fmp_rate_YYYY-MM-DD.jsonl` (see `docs/logs/fmp_rate_log.md`).
