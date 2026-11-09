#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────
# The backend's DESKTOP profile under test: config.settings_desktop, one SQLite FILE,
# no Postgres, Redis, celery worker or Docker.
#
#   infra/scripts/backend_tests_sqlite.sh                       # every test tagged `desktop`
#   infra/scripts/backend_tests_sqlite.sh devtools.tests.test_claims
#   SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools   # no tag filter
#
# WHY THIS EXISTS: `backend_tests.sh` runs everything on Postgres, so a migration or a query
# that only Postgres accepts is green there and breaks the desktop app at first boot. Two
# things here turn that red:
#   1. every migration is applied FROM ZERO to an empty file, twice — once by `migrate`
#      (so a breaking migration is named on its own, with a count), once by the test
#      runner building its own database;
#   2. the tests tagged `@tag('desktop')` — the behaviour the desktop profile depends on
#      (claims under the IMMEDIATE lock, credentials, the reaper) — run on that engine.
#
# The test database is a FILE (`DATABASES['default']['TEST']['NAME']` in settings_desktop),
# not Django's default shared in-memory one: it gets the same IMMEDIATE/WAL options the app
# boots with, and a test that opens a second thread gets a real second connection.
#
# Deps are a HARD gate, never a silent skip — same contract as backend_tests.sh.
# Python: set BACKEND_PY=/path/to/python (needs django + cryptography), else ./.venv, else python3.
# ──────────────────────────────────────────────────────────────────────────
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

PY=""
for cand in "${BACKEND_PY:-}" "$ROOT/.venv/bin/python" python3; do
  [ -n "$cand" ] || continue
  if "$cand" -c 'import django, cryptography, sqlite3' >/dev/null 2>&1; then PY="$cand"; break; fi
done
if [ -z "$PY" ]; then
  echo "✗ backend sqlite gate: no python with django + cryptography." >&2
  echo "  run: pip install -r services/backend/requirements.txt   (or set BACKEND_PY=...)" >&2
  exit 1
fi

SCRATCH="$(mktemp -d)"
trap 'rm -rf "$SCRATCH"' EXIT
mkdir -p "$SCRATCH/data"

# The four values the desktop app hands the backend, and nothing else: settings_desktop
# reads no `.env`. The secrets are minted per run so no key literal lives in the tree.
export DJANGO_SETTINGS_MODULE=config.settings_desktop
export VARIC_DATA_DIR="$SCRATCH/data"
export VARIC_PORT=$((18000 + RANDOM % 1000))
export VARIC_INSTALL_SECRET="$("$PY" -c 'import secrets; print(secrets.token_hex(32))')"
export VARIC_HOST_TOKEN="$("$PY" -c 'import secrets; print(secrets.token_hex(32))')"

cd "$ROOT/services/backend" || exit 1

echo "backend sqlite gate: migrating an empty SQLite file from zero"
if ! "$PY" manage.py migrate --noinput >"$SCRATCH/migrate.log" 2>&1; then
  echo "✗ backend sqlite gate: a migration does not apply on SQLite; log tail follows" >&2
  tail -40 "$SCRATCH/migrate.log" >&2
  exit 1
fi
echo "backend sqlite gate: $(grep -c '\.\.\. OK$' "$SCRATCH/migrate.log") migrations applied"

TAG=(--tag desktop)
[ "${SQLITE_LANE_ALL:-}" = 1 ] && TAG=()
"$PY" manage.py test ${TAG[@]+"${TAG[@]}"} "$@" --noinput 2>&1 | tee "$SCRATCH/test.log"
status=${PIPESTATUS[0]}
# Labels that match no `desktop`-tagged test run nothing, and Django calls that a pass.
if [ "$status" = 0 ] && grep -q '^Ran 0 tests' "$SCRATCH/test.log"; then
  echo "✗ backend sqlite gate: no test ran — none of these is tagged \`desktop\`;" \
    "SQLITE_LANE_ALL=1 runs them untagged" >&2
  exit 1
fi
exit "$status"
