#!/usr/bin/env bash
# Build, migrate and (re)start the production stack. Run on the server, from anywhere:
#   ./deploy/deploy.sh            deploy what is checked out
#   ./deploy/deploy.sh --pull     git pull first
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f .env ] || { echo "No .env: copy deploy/env.production.example to .env and fill it in." >&2; exit 1; }

if [ "${1:-}" = "--pull" ]; then
  git pull --ff-only
fi

# Compose files: COMPOSE_FILE from .env if set (e.g. to add docker-compose.shared-proxy.yml).
export COMPOSE_FILE="$(sed -n 's/^COMPOSE_FILE=//p' .env | tail -1)"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
compose() { docker compose "$@"; }

compose build
# Migrate before the new API starts, so it never runs against an old schema.
compose run --rm api alembic -c /app/apps/api/src/alembic.ini upgrade head
compose up -d --remove-orphans
docker image prune -f >/dev/null

compose ps
