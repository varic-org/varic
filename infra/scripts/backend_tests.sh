#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────
# Run Django backend suites (services/backend) against a Postgres, for preflight.
#
#   infra/scripts/backend_tests.sh agentbuilder.tests.test_api_workflow [more...]
#
# WHY THIS EXISTS: preflight had ZERO backend coverage — every check it runs is
# orchestrator/runner/preview_core. So when the workspace migration made
# Project.access_q require a membership, `agentbuilder.tests.test_api_workflow` went to
# 5 failures + 5 errors and sat red on main with nothing to notice. Neither CI nor
# preflight ran a single Django test.
#
# Deps are a HARD gate, never a silent skip — same contract as preflight's
# browser_gate: if we cannot get a Django or a Postgres we go RED with an install
# hint. A gate that skips itself is a gate that always passes.
#
# Postgres resolution:
#   1. POSTGRES_HOST + POSTGRES_PORT already in the env (CI service container).
#   2. Otherwise boot a THROWAWAY cluster with initdb/pg_ctl and tear it down on exit.
#   3. Neither -> RED.
# Python: set BACKEND_PY=/path/to/python (needs django + psycopg2), else ./.venv, else python3.
# ──────────────────────────────────────────────────────────────────────────
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

if [ "$#" -eq 0 ]; then
  echo "usage: backend_tests.sh <django-test-label> [...]" >&2
  exit 1
fi

# ── resolve a python that can talk to Django + Postgres ─────────────────────
PY=""
for cand in "${BACKEND_PY:-}" "$ROOT/.venv/bin/python" python3; do
  [ -n "$cand" ] || continue
  if "$cand" -c 'import django, psycopg2' >/dev/null 2>&1; then PY="$cand"; break; fi
done
if [ -z "$PY" ]; then
  echo "✗ backend gate: no python with django + psycopg2." >&2
  echo "  run: pip install -r services/backend/requirements.txt   (or set BACKEND_PY=...)" >&2
  exit 1
fi

PGUSER_="varic"
PGDB_="varic"

if [ -n "${POSTGRES_HOST:-}" ] && [ -n "${POSTGRES_PORT:-}" ]; then
  echo "backend gate: using the Postgres already in the env ($POSTGRES_HOST:$POSTGRES_PORT)"
  PGDB_="${POSTGRES_DB:-$PGDB_}"
  PGUSER_="${POSTGRES_USER:-$PGUSER_}"
  PGPASS_="${POSTGRES_PASSWORD:-pw}"
  PGHOST_="$POSTGRES_HOST"
  PGPORT_="$POSTGRES_PORT"
else
  # find a postgres server install (homebrew keg, or a distro path — neither is on PATH)
  PGBIN=""
  if command -v initdb >/dev/null 2>&1 && command -v pg_ctl >/dev/null 2>&1; then
    PGBIN="$(dirname "$(command -v initdb)")"
  else
    for d in /opt/homebrew/opt/postgresql@*/bin /usr/local/opt/postgresql@*/bin \
             /usr/lib/postgresql/*/bin; do
      if [ -x "$d/initdb" ] && [ -x "$d/pg_ctl" ]; then PGBIN="$d"; break; fi
    done
  fi
  if [ -z "$PGBIN" ]; then
    echo "✗ backend gate: no Postgres reachable and no initdb found." >&2
    echo "  start one and export POSTGRES_HOST/POSTGRES_PORT, or install a server:" >&2
    echo "    macOS:  brew install postgresql@14" >&2
    echo "    debian: apt-get install -y postgresql" >&2
    exit 1
  fi
  SCRATCH="$(mktemp -d)"
  PGDATA="$SCRATCH/pg"
  PGPORT_=$((5600 + RANDOM % 300))
  PGHOST_="localhost"
  PGPASS_="pw"
  cleanup() { "$PGBIN/pg_ctl" -D "$PGDATA" stop -m immediate >/dev/null 2>&1; rm -rf "$SCRATCH"; }
  trap cleanup EXIT
  echo "backend gate: booting a throwaway Postgres on :$PGPORT_ ($PGBIN)"
  # LC_ALL FOR THE CHILDREN, NOT FOR US. Postgres 18 on macOS refuses to start with
  # "postmaster became multithreaded during startup" when the locale is one it has to
  # ask macOS to resolve — the OS runs that lookup on a helper thread, and the
  # postmaster must be single-threaded when it forks. Every macOS dev on PG18 hits it,
  # the message names neither the locale nor the fix, and the workaround people find is
  # `LC_ALL=C` in their own shell — which fixes one laptop and nobody else's.
  #
  # Scoped to initdb/pg_ctl rather than exported, so the Django run below keeps the
  # developer's real locale: this cluster is thrown away in seconds and its collation
  # is nobody's business, but a test that formats a date or sorts a string should see
  # the environment CI and production have.
  LC_ALL=C "$PGBIN/initdb" -D "$PGDATA" -U "$PGUSER_" --auth=trust -E UTF8 >/dev/null 2>&1 || {
    echo "✗ backend gate: initdb failed" >&2; exit 1; }
  LC_ALL=C "$PGBIN/pg_ctl" -D "$PGDATA" -o "-p $PGPORT_ -k /tmp" -l "$PGDATA/log" start >/dev/null 2>&1 || {
    echo "✗ backend gate: could not start Postgres; log follows" >&2; cat "$PGDATA/log" >&2; exit 1; }
  "$PGBIN/createdb" -h "$PGHOST_" -p "$PGPORT_" -U "$PGUSER_" "$PGDB_" || {
    echo "✗ backend gate: createdb failed" >&2; exit 1; }
fi

# ── settings env that has NO default in config/settings.py ──────────────────
# `.env` is untracked, so a CI checkout (or any clean `git worktree`) has none and
# `config('DJANGO_SECRET_KEY')` raises UndefinedValueError at SETTINGS IMPORT — before a
# single test runs. Wiring this gate into preflight without these would have turned every
# PR red. Deliberately NOT defaulted in settings.py: a real deployment must fail loudly
# when its secret key is missing, so the test-only value lives here in the test harness.
# `:-` so a real env/.env always wins.
export DJANGO_SECRET_KEY="${DJANGO_SECRET_KEY:-test-secret-key-not-for-any-deployment}"
export CELERY_RESULT_BACKEND="${CELERY_RESULT_BACKEND:-cache+memory://}"
export CELERY_BROKER_URL="${CELERY_BROKER_URL:-memory://}"
# CREDENTIAL_ENCRYPTION_KEY defaults to '' in settings, so it does not break the IMPORT — it
# breaks the first test that saves a ProjectCredential, with CredentialEncryptionError. Same
# class of bug as DJANGO_SECRET_KEY above and invisible for the same reason: a developer's
# untracked `.env` supplies it, a CI checkout does not. Generated fresh for each run so no
# key literal ever lives in the tree (a committed key is a shared key).
export CREDENTIAL_ENCRYPTION_KEY="${CREDENTIAL_ENCRYPTION_KEY:-$("$PY" -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')}"

# DJANGO_TEST_PARALLEL=N splits the run over N processes, each on its own clone of the test
# database. Set by test_gate.py for its whole-app run only: preflight's calls each name a few
# modules, where cloning the database costs more than it saves. Needs `tblib`
# (requirements-dev.txt), or a failing test's traceback cannot cross back to the parent.
cd "$ROOT/services/backend" || exit 1
POSTGRES_DB="$PGDB_" POSTGRES_USER="$PGUSER_" POSTGRES_PASSWORD="$PGPASS_" \
POSTGRES_HOST="$PGHOST_" POSTGRES_PORT="$PGPORT_" \
  "$PY" manage.py test "$@" --noinput ${DJANGO_TEST_PARALLEL:+--parallel "$DJANGO_TEST_PARALLEL"}
exit $?
