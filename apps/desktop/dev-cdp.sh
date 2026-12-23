#!/usr/bin/env bash
# Dev launcher for the varic desktop app.
#
#   bash apps/desktop/dev.sh
#
# The app starts its own backend (services/backend on its desktop profile: one SQLite file,
# no Docker, no Redis), so this needs three things and makes each if it is missing:
#   - a Python venv with services/backend/requirements-desktop.txt
#       ($VARIC_BACKEND_VENV, default ~/.varic-backend-venv)
#   - the built web UI (apps/frontend/dist), rebuilt when its sources are newer
#   - the pinned agent CLIs release bundles (build/claude-cli/bin)
#
# The app opens on the Varic sign-in, against the lane's hosted server. On the `local` lane
# that server is this checkout's docker compose stack, so it is started here when it is not
# answering (VARIC_DEV_NO_STACK=1 skips that; a deployed lane never touches Docker).
#
# Data lives in <Electron userData>${VARIC_DEV_DATA_SUFFIX:--dev}-backend (lib/devdata.js) —
# never the installed app's dir.
#
# No hot reload: the page must come from the backend's own origin for its CSRF check, so
# the app serves the built dist. Rebuilds happen on the next launch (below).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"        # apps/desktop
ROOT="$(cd "$HERE/../.." && pwd)"            # repo root
BACKEND_VENV="${VARIC_BACKEND_VENV:-$HOME/.varic-backend-venv}"
# The desktop profile's file: the hosted requirements plus the Claude CLI driver that setup,
# chat and ticket extraction on a Claude subscription run through.
REQUIREMENTS="$ROOT/services/backend/requirements-desktop.txt"

# This checkout's VARIC_* keys, out of the repo-root .env. SOURCED BEFORE the lane block
# below, on purpose: precedence stays outer env > repo-root .env > apps/desktop/.env. A
# worktree uses it to claim its own dev profile (VARIC_DEV_DATA_SUFFIX, which is what lets
# two worktrees' apps run at once — main.js's dev-isolation block has the why). A plain
# clone has no such keys.
. "$ROOT/infra/scripts/env_worktree.sh"

# The lane is which HOSTED server the app knows about: where the Cloud window goes and
# where in-app feedback is forwarded. The local backend does not depend on it.
#
# apps/desktop/.env (gitignored) is where a deployed lane's hosts live (VARIC_LANE_*),
# loaded the same way release.sh loads it. `.env` SUPPLIES HOSTS. IT DOES NOT CHOOSE THE
# LANE: that file is shared with release.sh, which needs `VARIC_ENV=uat` to bake a .dmg,
# and importing that choice here would stop a release machine running dev at all (a dev
# checkout has no VARIC_LANE_UAT_API_URL, and resolveEnvironment throws before the window
# opens). The developer's own environment wins, and with nothing set the answer is `local`.
#
# To point a dev run at a deployed lane, say so explicitly:
#   VARIC_ENV=uat bash apps/desktop/dev.sh
_outer_lane="${VARIC_ENV:-}"
if [ -f "$HERE/.env" ]; then set -a; . "$HERE/.env"; set +a; fi
VARIC_ENV="${_outer_lane:-local}"
export VARIC_ENV
unset _outer_lane

# ── The local lane's hosted server ───────────────────────────────────────────────────
# Only a signed-in user gets into the app (lib/cloudgate.js), and on the `local` lane the
# server it signs in to is this checkout's compose stack. With that down the window says
# "Can't reach your Varic server" and nothing names Docker — so when it is not answering,
# `compose up -d` here. That also repairs "up but stale": containers restored by `restart:
# unless-stopped` keep the config they were CREATED with, and a backend that exited over a
# compose-file change is a backend that does not answer.
#
# The address is read from lib/environments.js, the table the app itself reads, so the poll
# cannot check another port than the one the app then signs in to.
#
# Skip it with VARIC_DEV_NO_STACK=1 (you run the stack some other way).
_api_code() {
  local code
  code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 "$1/api/docs" 2>/dev/null) || code=000
  printf '%s\n' "$code"
}

# The API answering is not the whole of it. The window opens `<address>/login` and that page
# calls the API as that origin, so the address has to be the FRONT DOOR (app + /api on one
# origin) and the backend has to trust it. A checkout whose .env predates that — the lane key
# pinned to the backend port, or CORS/CSRF without the front door — passes the poll above and
# then shows a 404 or a sign-in that fails with no reason. Say which, and the one command.
_app_origin_ok() {
  local api="$1" i code=000 key
  for key in CORS_ALLOWED_ORIGINS CSRF_TRUSTED_ORIGINS; do
    if [ -f "$ROOT/.env" ] && ! sed -n "s/^$key=//p" "$ROOT/.env" | tail -n 1 | tr -d "\"'" | tr ',' '\n' | grep -qxF "$api"; then
      echo "✗ dev: $key in $ROOT/.env does not list $api, the address the app signs in at — sign-in would fail with no reason given." >&2
      echo "  Run: (cd $ROOT && bash infra/scripts/worktree_env.sh && docker compose up -d)" >&2
      return 1
    fi
  done
  # vite starts after nginx and the backend on a cold stack: give the page a minute.
  for i in $(seq 1 30); do
    code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 "$api/login" 2>/dev/null) || code=000
    [ "$code" = "200" ] && return 0
    [ "$code" = "404" ] && break
    sleep 2
  done
  echo "✗ dev: $api answers /api but not the sign-in page (/login: $code) — the app would open on an error." >&2
  if [ "$code" = "404" ]; then
    echo "  That address is the backend, not the front door: this checkout's .env pins VARIC_LANE_LOCAL_API_URL to it." >&2
    echo "  Run: (cd $ROOT && bash infra/scripts/worktree_env.sh && docker compose up -d)" >&2
  else
    echo "  The web UI container is not serving. See: (cd $ROOT && docker compose logs --tail=30 frontend front)" >&2
  fi
  return 1
}

_local_stack() {
  [ "$VARIC_ENV" = "local" ] || return 0
  if [ "${VARIC_DEV_NO_STACK:-0}" = "1" ]; then
    echo "==> VARIC_DEV_NO_STACK=1 — not checking the local stack"
    return 0
  fi

  local api
  api="$(cd "$HERE" && node -e "process.stdout.write(require('./lib/environments').resolveEnvironment('local').apiUrl)")" || {
    echo "✗ dev: could not read the local lane's address from lib/environments.js (is node on your PATH?)." >&2
    return 1
  }
  if [ "$(_api_code "$api")" = "200" ]; then
    _app_origin_ok "$api" || return 1
    echo "    local stack: answering on $api"
    return 0
  fi

  local docker=""
  if command -v docker >/dev/null 2>&1; then
    docker=docker
  elif [ -x /Applications/Docker.app/Contents/Resources/bin/docker ]; then
    # Docker Desktop's symlink into /usr/local/bin points at the copy it was first run from,
    # so it dangles once that DMG is unmounted and `docker` vanishes from PATH while the app
    # is installed and fine.
    docker=/Applications/Docker.app/Contents/Resources/bin/docker
    echo "    note: 'docker' is not on your PATH — using the copy inside Docker.app"
  else
    echo "✗ dev: the Varic server on $api is not answering, and no docker binary was found to start it." >&2
    echo "  Install Docker Desktop, start the stack yourself and set VARIC_DEV_NO_STACK=1, or use a deployed lane: VARIC_ENV=uat bash apps/desktop/dev.sh" >&2
    return 1
  fi

  if ! "$docker" info >/dev/null 2>&1; then
    echo "✗ dev: the Varic server on $api is not answering, and the Docker daemon is not either — start Docker Desktop and wait for it." >&2
    echo "  (An engine that accepts connections but never answers is wedged: quit Docker Desktop and reopen it.)" >&2
    return 1
  fi

  if [ ! -f "$ROOT/.env" ]; then
    echo "✗ dev: $ROOT/.env is missing, and docker compose cannot start without it. Run: cp .env.example .env" >&2
    return 1
  fi

  echo "==> The Varic server on $api is not answering — starting the local stack (docker compose up -d; the first run builds the images) ..."
  if ! (cd "$ROOT" && "$docker" compose up -d >/dev/null 2>&1); then
    echo "✗ dev: 'docker compose up -d' failed. Run it yourself to see why:" >&2
    echo "    cd $ROOT && docker compose up -d" >&2
    return 1
  fi

  # Health is the backend ANSWERING, not the container existing. Migrations run on boot, so
  # a cold start takes a while: poll for two minutes rather than judge the first refusal.
  local i code=000
  for i in $(seq 1 60); do
    code="$(_api_code "$api")"
    [ "$code" = "200" ] && break
    sleep 2
  done
  if [ "$code" != "200" ]; then
    echo "✗ dev: the local stack started, but the Varic server is still not answering on $api after two minutes (last status: $code)." >&2
    echo "  Services:" >&2
    (cd "$ROOT" && "$docker" compose ps -a --format '    {{.Name}}  {{.Status}}' 2>/dev/null) >&2 || true
    echo "  Most recent backend output:" >&2
    (cd "$ROOT" && "$docker" compose logs --tail=15 backend 2>/dev/null | sed 's/^/    /') >&2 || true
    return 1
  fi
  _app_origin_ok "$api" || return 1
  echo "    local stack: answering on $api"
}

_local_stack || exit 1

# ── Python for the backend ───────────────────────────────────────────────────────────
_venv_python() {
  local p
  for p in "$1/bin/python" "$1/bin/python3" "$1/Scripts/python.exe"; do  # the last: Windows
    [ -x "$p" ] && { printf '%s\n' "$p"; return 0; }
  done
  return 1
}

# The backend needs 3.12 (CODEBASE_RULEBOOK.md, "Python version"). Probe by RUNNING each
# candidate — being on PATH is not proof it executes.
_host_python312() {
  local c
  for c in python3.12 python3 python; do
    command -v "$c" >/dev/null 2>&1 || continue
    "$c" -c 'import sys; sys.exit(0 if sys.version_info[:2] >= (3, 12) else 1)' >/dev/null 2>&1 \
      && { printf '%s\n' "$c"; return 0; }
  done
  return 1
}

PY="$(_venv_python "$BACKEND_VENV" || true)"
if [ -z "$PY" ]; then
  HOST_PY="$(_host_python312)" || {
    echo "✗ no Python 3.12+ found (tried python3.12, python3, python). Install one and re-run." >&2
    exit 1
  }
  echo "==> Creating the backend venv at $BACKEND_VENV with $HOST_PY (one-time) ..."
  "$HOST_PY" -m venv "$BACKEND_VENV"
  PY="$(_venv_python "$BACKEND_VENV")" || {
    echo "✗ created $BACKEND_VENV but found no interpreter under bin/ or Scripts/." >&2
    exit 1
  }
  echo "==> Installing $REQUIREMENTS into it (a few minutes) ..."
  # `$PY -m pip`, not the pip executable: the install cannot land in another interpreter.
  # websockets: the box agent's channel (services/host_agent), which that file does not name.
  "$PY" -m pip install -q -r "$REQUIREMENTS" websockets
else
  echo "    backend venv: $BACKEND_VENV"
fi

if ! "$PY" -c 'import django, gunicorn, cryptography, requests, claude_agent_sdk, websockets, slack_sdk, playwright' 2>/dev/null; then
  echo "✗ $BACKEND_VENV is missing backend deps. Run:" >&2
  echo "    \"$PY\" -m pip install -r $REQUIREMENTS websockets" >&2
  exit 1
fi

# Chat's "make a PDF" drives a headless Chromium (services/llm_core/browser.py); the release
# bundles one (pw-browsers), dev uses Playwright's own cache. Idempotent: present, it is a no-op.
if ! "$PY" -m playwright install chromium-headless-shell >/dev/null 2>&1; then
  echo "⚠  could not install Playwright's Chromium (offline?) — chat cannot make PDFs until it is" >&2
fi

# The pinned Agent SDK, without its bundled claude: the release ships one claude, and dev runs
# the same one (build/claude-cli/bin, below). An SDK off the pin is re-resolved from the file.
DROP_SDK_CLI="$ROOT/infra/scripts/drop_sdk_bundled_cli.sh"
if ! bash "$DROP_SDK_CLI" "$PY"; then
  echo "==> claude-agent-sdk is not the pinned one — re-installing $REQUIREMENTS ..."
  # Offline must not stop the app: warn and run the SDK that is there.
  if "$PY" -m pip install -q -r "$REQUIREMENTS" websockets && bash "$DROP_SDK_CLI" "$PY"; then :; else
    echo "⚠  could not move claude-agent-sdk to the pin (offline?) — running the installed one" >&2
  fi
fi

# ── The web UI the backend serves ────────────────────────────────────────────────────
# Rebuilt when MISSING or STALE. A missing-only check meant a dist built once was served
# forever: you edit a component, relaunch, and the app shows you the OLD one with nothing
# saying so. EVERY input vite reads counts, not just the obvious code: `public/` is copied
# verbatim into the bundle and `vite.config.js` decides how it is built.
_ui_stale() {
  [ ! -f "$ROOT/apps/frontend/dist/index.html" ] && return 0
  local newer
  newer=$(find "$ROOT/apps/frontend/src" "$ROOT/apps/frontend/index.html" \
               "$ROOT/apps/frontend/public" "$ROOT/apps/frontend/vite.config.js" \
               "$ROOT/packages/ui/src" \
               -newer "$ROOT/apps/frontend/dist/index.html" -print -quit 2>/dev/null)
  [ -n "$newer" ]
}
if _ui_stale; then
  echo "==> Building the web UI (apps/frontend/dist) — missing, or sources changed since the last build ..."
  # npm workspaces HOISTS binaries to the repo-root node_modules/.bin. Prefer the hoisted
  # binary, fall back to the per-app one, then to npx.
  if [ -x "$ROOT/node_modules/.bin/vite" ]; then
    (cd "$ROOT/apps/frontend" && "$ROOT/node_modules/.bin/vite" build)
  elif [ -x "$ROOT/apps/frontend/node_modules/.bin/vite" ]; then
    (cd "$ROOT/apps/frontend" && "$ROOT/apps/frontend/node_modules/.bin/vite" build)
  else
    (cd "$ROOT/apps/frontend" && npx --no-install vite build)
  fi
else
  echo "    web UI: apps/frontend/dist is current"
fi

# ── The agent CLIs ───────────────────────────────────────────────────────────────────
# Stage the SAME pinned CLIs release bundles, so a dev run drives the versions the app
# ships instead of whatever is installed globally — or, for codex and pi, nothing at all.
#
# Each bundle-*.sh is idempotent — it keeps a staged binary only when it reports the pin, so
# a bump restages here too — and they are the same scripts electron-builder's beforePack
# runs. A failure here is a WARNING, never fatal: no network on a train must not stop the
# app booting. lib/hostenv.js then falls back to the bare name on PATH.
CLI_BIN="$HERE/build/claude-cli/bin"
if [ "${VARIC_USE_SYSTEM_CLIS:-0}" = "1" ]; then
  echo "==> VARIC_USE_SYSTEM_CLIS=1 — using the CLIs on your PATH, not the bundled pins"
else
  for cli in claude codex pi mise; do
    bash "$HERE/scripts/bundle-$cli.sh" >/dev/null 2>&1 \
      || echo "    WARNING: could not stage the pinned $cli — dev will fall back to the system $cli (if any)"
  done
  # Say which copy each CLI resolves to: drift between dev and release is the thing this
  # block exists to prevent.
  for cli in claude codex; do
    if [ -x "$CLI_BIN/$cli" ]; then
      echo "    $cli: bundled $(cd /tmp && env -i PATH=/usr/bin "$CLI_BIN/$cli" --version 2>/dev/null | head -1)"
    elif command -v "$cli" >/dev/null 2>&1; then
      echo "    $cli: SYSTEM $(command -v "$cli") — not the shipped pin"
    else
      echo "    $cli: MISSING — harnesses that need it will fail with 'spawn $cli ENOENT'"
    fi
  done
fi

# ── What the app reads ───────────────────────────────────────────────────────────────
export VARIC_BACKEND_PYTHON="$PY"
# The runners (services/runner) need only what this venv already has. An explicit
# VARIC_PYTHON still wins.
export VARIC_PYTHON="${VARIC_PYTHON:-$PY}"

echo "    data:   <Electron userData>${VARIC_DEV_DATA_SUFFIX:--dev}-backend"
echo "==> Launching varic (VARIC_BACKEND_PYTHON=$VARIC_BACKEND_PYTHON, lane=$VARIC_ENV)"

cd "$HERE"
# Since Electron 42 `npm ci` no longer downloads Electron itself; fetch it here (a no-op once
# present) so a failed download is named before launch, not inside the app's output.
npx --no-install install-electron || { echo "✗ dev: could not download Electron. Run: (cd $HERE && npx --no-install install-electron)" >&2; exit 1; }
# EVERY terminal inside VS Code exports ELECTRON_RUN_AS_NODE=1, including the one an agent
# runs in. Electron then executes main.js as plain Node, `require('electron').app` is
# undefined, and the app dies on a stack trace that says nothing about the cause. The
# variable belongs to the editor that spawned this shell, never to the app being launched.
unset ELECTRON_RUN_AS_NODE
exec npm run dev -- --remote-debugging-port=9334
