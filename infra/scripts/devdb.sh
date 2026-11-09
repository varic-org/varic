#!/usr/bin/env bash
# Maintainer DB/devtools helpers (once forwarded by the retired deploy.sh):
#   bash infra/scripts/devdb.sh logs [service] | dump | restore <file.gz> | devtools-push | devtools-pull
set -euo pipefail
# The machine's own deployment values (.env.claude at the repo root; an exported variable wins).
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/env_claude.sh"

# The clone this script lives in, wherever it was cloned (not a fixed /opt path).
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE="docker compose --env-file .env.prod -f docker-compose.prod.yml"
LOCAL_COMPOSE="docker compose -f docker-compose.yml"

# Read a single value from a KEY=VALUE env file
_env() { grep "^${2}=" "$1" 2>/dev/null | cut -d= -f2; }

# ─── LOGS ─────────────────────────────────────────────────────────────────────
logs() {
    cd "$REPO_DIR"
    $COMPOSE logs -f "${2:-}"
}

# ─── DUMP (run locally to export the full DB) ─────────────────────────────────
dump() {
    local DUMPS_DIR="$(pwd)/dumps"
    mkdir -p "$DUMPS_DIR"
    local TIMESTAMP; TIMESTAMP=$(date +%Y%m%d_%H%M%S)
    local OUTFILE="$DUMPS_DIR/varic_${TIMESTAMP}.sql.gz"

    local DB_USER; DB_USER=$(_env .env POSTGRES_USER)
    local DB_NAME; DB_NAME=$(_env .env POSTGRES_DB)

    if [[ -z "$DB_USER" || -z "$DB_NAME" ]]; then
        echo "Error: could not read POSTGRES_USER / POSTGRES_DB from .env"
        exit 1
    fi

    echo "=== Dumping $DB_NAME as $DB_USER ==="
    $LOCAL_COMPOSE exec -T db pg_dump \
        -U "$DB_USER" \
        --no-owner --no-acl \
        "$DB_NAME" | gzip > "$OUTFILE"

    echo "=== Dump saved: $OUTFILE ==="
    ls -lh "$OUTFILE"
}

# ─── RESTORE (run on prod VM to import a dump) ────────────────────────────────
restore() {
    local DUMPFILE="${2:-}"
    if [[ -z "$DUMPFILE" ]]; then
        echo "Usage: $0 restore <path/to/varic_YYYYMMDD_HHMMSS.sql.gz>"
        exit 1
    fi
    if [[ ! -f "$DUMPFILE" ]]; then
        echo "Error: file not found: $DUMPFILE"
        exit 1
    fi

    local ENV_FILE=".env.prod"
    if [[ ! -f "$ENV_FILE" ]]; then
        ENV_FILE=".env"  # fallback for local testing
    fi

    local DB_USER; DB_USER=$(_env "$ENV_FILE" POSTGRES_USER)
    local DB_NAME; DB_NAME=$(_env "$ENV_FILE" POSTGRES_DB)

    if [[ -z "$DB_USER" || -z "$DB_NAME" ]]; then
        echo "Error: could not read POSTGRES_USER / POSTGRES_DB from $ENV_FILE"
        exit 1
    fi

    echo "=== Restoring $DB_NAME from $DUMPFILE ==="
    gunzip -c "$DUMPFILE" | $COMPOSE exec -T db psql \
        -U "$DB_USER" \
        "$DB_NAME"

    echo "=== Restore complete! ==="
}

# ─── DEVTOOLS PUSH (local devtools data → prod) ───────────────────────────────
devtools-push() {
    local TMPFILE="/tmp/devtools_push.json"
    local SSH_ALIAS="${PROD_SSH_ALIAS:-<your-prod-ssh-alias>}"
    local PROD_DIR="/opt/varic"
    local PROD_COMPOSE="docker compose --env-file .env.prod -f docker-compose.prod.yml"

    echo "=== Dumping local devtools data ==="
    $LOCAL_COMPOSE run --rm backend python manage.py dumpdata devtools --indent=2 > "$TMPFILE"
    echo "Fixture: $TMPFILE ($(wc -l < "$TMPFILE") lines)"

    echo "=== Copying fixture to prod ==="
    scp "$TMPFILE" "${SSH_ALIAS}:/tmp/devtools_push.json"

    echo "=== Clearing prod devtools tables ==="
    ssh "$SSH_ALIAS" "cd ${PROD_DIR} && ${PROD_COMPOSE} run --rm backend python manage.py shell -c \
        \"from devtools.models import DevToolsAgent, DevToolsTicket; DevToolsTicket.objects.all().delete(); DevToolsAgent.objects.all().delete()\""

    echo "=== Loading fixture into prod ==="
    ssh "$SSH_ALIAS" "cd ${PROD_DIR} && cat /tmp/devtools_push.json | ${PROD_COMPOSE} run --rm -i backend python manage.py loaddata --format=json -"

    echo "=== Cleaning up ==="
    rm -f "$TMPFILE"
    ssh "$SSH_ALIAS" "rm -f /tmp/devtools_push.json"

    echo "=== devtools-push complete! ==="
}

# ─── DEVTOOLS PULL (prod devtools data → local) ───────────────────────────────
devtools-pull() {
    local TMPFILE="/tmp/devtools_pull.json"
    local SSH_ALIAS="${PROD_SSH_ALIAS:-<your-prod-ssh-alias>}"
    local PROD_DIR="/opt/varic"
    local PROD_COMPOSE="docker compose --env-file .env.prod -f docker-compose.prod.yml"

    echo "=== Dumping prod devtools data ==="
    ssh "$SSH_ALIAS" "cd ${PROD_DIR} && ${PROD_COMPOSE} run --rm backend python manage.py dumpdata devtools --indent=2 > /tmp/devtools_pull.json"
    echo "Prod fixture written on server"

    echo "=== Copying fixture from prod ==="
    scp "${SSH_ALIAS}:/tmp/devtools_pull.json" "$TMPFILE"
    echo "Local copy: $TMPFILE ($(wc -l < "$TMPFILE") lines)"

    PROD_TICKET_IDS=$(python3 -c "
import json
with open('$TMPFILE') as f:
    data = json.load(f)
ids = [item['pk'] for item in data if item['model'] == 'devtools.devtoolsticket']
print(' '.join(ids))
" 2>/dev/null || echo "")

    echo "=== Checking for local-only tickets ==="
    $LOCAL_COMPOSE run --rm backend python manage.py shell -c "
from devtools.models import DevToolsTicket
prod_ids = set(filter(None, '$PROD_TICKET_IDS'.split()))
local_only = list(DevToolsTicket.objects.exclude(id__in=prod_ids)) if prod_ids else list(DevToolsTicket.objects.all())
if local_only:
    print(f'Preserving {len(local_only)} local-only ticket(s) not on prod:')
    for t in local_only:
        print(f'  {t.id} [{t.status}]: {t.what_to_do[:60]}')
else:
    print('No local-only tickets.')
" 2>/dev/null

    echo "=== Merging prod fixture into local (no wipe) ==="
    cat "$TMPFILE" | $LOCAL_COMPOSE run --rm -i backend python manage.py loaddata --format=json -

    echo "=== Cleaning up ==="
    rm -f "$TMPFILE"
    ssh "$SSH_ALIAS" "rm -f /tmp/devtools_pull.json"

    echo "=== devtools-pull complete! ==="
}

case "${1:-}" in
    logs)           logs "$@" ;;
    dump)           dump ;;
    restore)        restore "$@" ;;
    devtools-push)  devtools-push ;;
    devtools-pull)  devtools-pull ;;
    *)
        echo "Usage: $0 [logs|dump|restore|devtools-push|devtools-pull] [args]"
        echo "  logs [service]     — tail logs (e.g. logs backend)"
        echo "  dump               — export local DB to dumps/ (run locally)"
        echo "  restore <file.gz>  — import dump into prod DB (run on VM)"
        echo "  devtools-push      — push local devtools agents+tickets → prod (run locally)"
        echo "  devtools-pull      — pull prod devtools agents+tickets → local (run locally)"
        exit 1
        ;;
esac
