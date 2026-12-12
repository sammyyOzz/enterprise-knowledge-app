#!/usr/bin/env bash
# Back up the database and the uploaded files into ./backups, keeping the last 14 of each.
# Run daily from cron, e.g.:  15 3 * * * /home/deploy/enterprise-knowledge-app/deploy/backup.sh
# Copy ./backups off the server too: a backup on the same disk does not survive losing the disk.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a

mkdir -p backups
stamp=$(date +%F-%H%M)
# Compose files: COMPOSE_FILE from .env if set (e.g. to add docker-compose.shared-proxy.yml).
export COMPOSE_FILE="$(sed -n 's/^COMPOSE_FILE=//p' .env | tail -1)"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
compose() { docker compose "$@"; }

compose exec -T db pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB" > "backups/db-$stamp.dump"
compose exec -T minio tar -C /data -czf - . > "backups/files-$stamp.tar.gz"

ls -1t backups/db-*.dump | tail -n +15 | xargs -r rm --
ls -1t backups/files-*.tar.gz | tail -n +15 | xargs -r rm --
