#!/usr/bin/env bash
# Start, stop or restart the Market Insights stack.
#
# Usage: scripts/stack.sh <be|fe> <up|down|restart>
#   be  backend: API + Postgres + Redis via docker compose (dev stack, hot reload)
#   fe  frontend: not available yet
#
# Examples:
#   scripts/stack.sh be up
#   scripts/stack.sh be restart     # down + up, picks up .env changes
#   scripts/stack.sh be down
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE=(docker compose -f "$ROOT/docker-compose.yml" -f "$ROOT/docker-compose.dev.yml")
READY_URL="http://localhost:8000/health/ready"
READY_TIMEOUT_SEC=60

usage() {
    echo "Usage: $(basename "$0") <be|fe> <up|down|restart>" >&2
    exit 2
}

wait_ready() {
    echo "Waiting for $READY_URL ..."
    local waited=0
    until curl -fsS "$READY_URL" >/dev/null 2>&1; do
        if ((waited >= READY_TIMEOUT_SEC)); then
            echo "API not ready after ${READY_TIMEOUT_SEC}s. Check: docker compose logs api" >&2
            return 1
        fi
        sleep 2
        waited=$((waited + 2))
    done
    echo "API ready: $(curl -fsS "$READY_URL")"
}

be_up() {
    cd "$ROOT"
    [[ -f .env ]] || { echo ".env not found in $ROOT (see .env.example)" >&2; exit 1; }
    # Bind-mounted by compose for the FMP rate log; create it so it is not root-owned.
    mkdir -p logs
    "${COMPOSE[@]}" up --build -d
    wait_ready
}

be_down() {
    cd "$ROOT"
    "${COMPOSE[@]}" down
}

[[ $# -eq 2 ]] || usage
target="$1"
action="$2"

case "$target" in
    be)
        case "$action" in
            up) be_up ;;
            down) be_down ;;
            restart) be_down && be_up ;;
            *) usage ;;
        esac
        ;;
    fe)
        case "$action" in
            up | down | restart)
                echo "Frontend is not set up yet; nothing to $action." >&2
                exit 1
                ;;
            *) usage ;;
        esac
        ;;
    *) usage ;;
esac
