#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────
# preflight, in a pinned container. Same gate, same script, no host dependency.
#
#   bash infra/scripts/preflight-docker.sh              # the whole gate
#   bash infra/scripts/preflight-docker.sh --shell      # a shell in the box, to debug it
#   bash infra/scripts/preflight-docker.sh --rebuild    # force an image rebuild
#   bash infra/scripts/preflight-docker.sh --run 'infra/scripts/test_gate.py'
#                                                       # a DIFFERENT gate, same pinned box
#
# `--run` exists because the unit-test gate (test_gate.py) needs the identical environment —
# 3.12, node 20, chromium, a Postgres — and CI was maintaining that setup twice: once as a
# ladder of GitHub Actions steps and once here. Two descriptions of one environment is the
# drift this file was written to end; the second copy is now this flag.
#
# WHY. infra/scripts/preflight.sh reads the HOST's python, node and chromium, so its verdict
# depended on the machine. On 2026-08-27 a py3.14 venv turned it red for ~20 minutes with
# AttributeErrors inside Django's test client — nothing to do with the code under test — and
# the only way past was SKIP_PREFLIGHT=1. This pins 3.12 (what CI pins, what the backend image
# already uses) so the gate answers the same everywhere.
#
# The host script is NOT replaced: it still runs directly for anyone whose environment already
# matches, and it is what executes inside the container. One gate, two ways to reach it.
# ──────────────────────────────────────────────────────────────────────────
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
CF="docker-compose.preflight.yml"
SVC=preflight

# The container runs as a fixed uid and the repo is bind-mounted, so the two must agree or the
# gate cannot write the frontend build it makes on demand. On Linux that means passing the
# caller's uid (the CI box's user is not 1000 — see infra/docker/Dockerfile.preflight). On
# macOS, Docker Desktop maps ownership itself and overriding it would change nothing except
# invalidating everyone's cached image layer.
if [ "$(uname -s)" = "Linux" ]; then
  export PREFLIGHT_UID="${PREFLIGHT_UID:-$(id -u)}"
fi
# A DISTINCT COMPOSE PROJECT, and this is not cosmetic. Compose derives the project name from
# the directory, so the gate would land in the SAME project as the dev stack — and the cleanup
# below would then treat a running backend/celery/db as orphans of this file and remove them.
# Tearing down someone's dev stack as a side effect of verifying a release is not a trade
# anyone would accept; it is also silent, because `down` reports success either way.
# Overridable so two gates can run CONCURRENTLY on one machine — which is exactly what the CI
# box does (preflight and the unit-test gate, on two runner instances). Sharing a project name
# would mean sharing containers and volumes: the second `down` in the cleanup trap below would
# tear the first run's database out from under it, and the failure would read as a flaky test.
PROJECT="${PREFLIGHT_PROJECT:-varic-preflight}"
dc() { docker compose -p "$PROJECT" -f "$CF" "$@"; }

docker info >/dev/null 2>&1 || {
  echo "✗ preflight-docker: the Docker daemon is not running." >&2
  exit 1
}

REBUILD=0
SHELL_ONLY=0
GATE_CMD='bash infra/scripts/preflight.sh'
while [ "$#" -gt 0 ]; do
  case "$1" in
    --rebuild) REBUILD=1 ;;
    --shell)   SHELL_ONLY=1 ;;
    --run)
      shift
      [ "$#" -gt 0 ] || { echo "--run needs a command" >&2; exit 2; }
      GATE_CMD="$1"
      ;;
    *) echo "unknown flag '$1' (expected --rebuild | --shell | --run <cmd>)" >&2; exit 2 ;;
  esac
  shift
done

# NOT --volumes: the named volumes hold node_modules, and dropping them makes every run pay
# for `npm ci` again. Containers go, the cache stays. `preflight-docker.sh --rebuild` is the
# way to start clean.
cleanup() { dc down >/dev/null 2>&1 || true; }
trap cleanup EXIT

echo "==> Building the preflight image (cached after the first run) …"
if [ "$REBUILD" = "1" ]; then
  dc build --no-cache "$SVC"
else
  dc build "$SVC"
fi

# One-time, inside the container: dependencies the gate shells out to. Idempotent — a warm
# volume skips straight past. `npm ci` for the workspaces AND for apps/extension separately,
# because the extension is deliberately NOT a workspace member (apps/extension is standalone
# like apps/desktop) and a bare `npm ci` therefore leaves it empty — which preflight reads as
# "skip the extension suite" rather than as an error.
SETUP='
set -e
git config --global --add safe.directory /repo
git config --global user.email "preflight@varic.local"
git config --global user.name "preflight"
if [ ! -d node_modules/.bin ]; then
  echo "--- npm ci (workspaces) ---"
  npm ci
fi
if [ ! -d apps/extension/node_modules/.bin ]; then
  echo "--- npm ci (apps/extension, standalone) ---"
  npm ci --prefix apps/extension
fi
# apps/frontend/dist. preflight.sh builds this on demand, but only at the BROWSER gate; the
# desktop-profile e2e and the backend smoke serve dist before that. A fresh CI checkout has
# none, so it is built here, in the one place both gates go through.
if [ ! -d apps/frontend/dist ]; then
  echo "--- npm run build -w apps/frontend (the desktop-profile e2e + the browser gate serve dist) ---"
  npm run build -w apps/frontend
fi
'

if [ "$SHELL_ONLY" = "1" ]; then
  echo "==> Shell in the preflight box. The gate is: bash infra/scripts/preflight.sh"
  dc run --rm "$SVC" bash -lc "$SETUP"' exec bash'
  exit $?
fi

# Variables a --run command needs from the host, by NAME (PREFLIGHT_PASS_ENV, space separated):
# `-e NAME` copies the value without it ever appearing on a command line. The gate itself gets
# none — its environment stays pinned.
PASS=()
for name in ${PREFLIGHT_PASS_ENV:-}; do PASS+=(-e "$name"); done

echo "==> Running the gate: $GATE_CMD"
set +e
dc run --rm ${PASS[@]+"${PASS[@]}"} "$SVC" bash -lc "$SETUP
$GATE_CMD"
STATUS=$?
set -e

if [ "$STATUS" = "0" ]; then
  echo "✓ preflight (containerised) PASSED"
else
  echo "✗ preflight (containerised) FAILED — exit $STATUS." >&2
  # Deliberately NOT "so it must be the code". The pinned box removes the HOST as a variable;
  # it does not make the image right. The first real run failed eight journeys and every one
  # was a gap in this image — a missing ps, pkill, lsof or gh, or root ignoring the file
  # permissions three degradation tests depend on. Claiming "it is the code" would have sent
  # someone hunting a bug that was not there.
  echo "  The environment is PINNED, so this reproduces anywhere — but check the image" >&2
  echo "  before the code: a missing binary here reads as a broken feature." >&2
fi
exit "$STATUS"
