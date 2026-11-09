#!/bin/bash
# Bundle a relocatable standalone CPython + the deps of everything the app runs on it
# (services/backend on its desktop profile, the runner, the box agent) into
# desktop/build/py-runtime/. The result runs with NO dependency on system Python.
# Invoked by electron-builder beforePack (see package.json) and runnable directly.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="$(dirname "$SCRIPT_DIR")"
# desktop now lives at apps/desktop (monorepo regroup 2026-06-24): repo root is
# two levels up from apps/desktop, not one.
REPO_ROOT="$(dirname "$(dirname "$DESKTOP_DIR")")"

# Pinned python-build-standalone release (relocatable, ships pip).
PY_VERSION_TAG="cpython-3.12.13+20260610"
PBS_RELEASE="20260610"
# The build for the machine that is building: the app ships the Python (and, below, the
# Chromium) of the platform it is packed on, so a Linux app is built on Linux and a Windows
# one on Windows (under Git Bash, which is what `uname` answers MINGW/MSYS for).
# PY_IN_RUNTIME is where that archive keeps its interpreter: Windows has `python.exe` at the
# root and no bin/. lib/hostenv.js `bundledPython` names the same two paths for the app.
# PY_SERVER is what serves the app there: waitress on Windows (config/serve_windows.py), and
# gunicorn still, because the desktop profile's modules import it without starting it.
PY_IN_RUNTIME="bin/python3"
PY_SERVER="gunicorn"
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64)               PY_TARGET="aarch64-apple-darwin" ;;
  Darwin-x86_64)              PY_TARGET="x86_64-apple-darwin" ;;
  Linux-x86_64)               PY_TARGET="x86_64-unknown-linux-gnu" ;;
  Linux-aarch64|Linux-arm64)  PY_TARGET="aarch64-unknown-linux-gnu" ;;
  MINGW*-x86_64|MSYS*-x86_64|CYGWIN*-x86_64)
    PY_TARGET="x86_64-pc-windows-msvc"; PY_IN_RUNTIME="python.exe"; PY_SERVER="gunicorn,waitress" ;;
  *) echo "Error: no bundled Python for $(uname -s) $(uname -m)." >&2; exit 1 ;;
esac
ASSET="${PY_VERSION_TAG}-${PY_TARGET}-install_only.tar.gz"
URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_RELEASE}/${ASSET}"

BUILD_DIR="${DESKTOP_DIR}/build"
RUNTIME_DIR="${BUILD_DIR}/py-runtime"
# Bundled Playwright browsers dir — shipped via extraResources (pw-browsers) so the
# Chromium behind chat's "make a PDF" is self-contained (NO system Chrome / ~/.cache).
# The app points its server at it (lib/backend/launch.js, PLAYWRIGHT_BROWSERS_PATH).
PW_BROWSERS_DIR="${BUILD_DIR}/pw-browsers"
TARBALL="${BUILD_DIR}/${ASSET}"
PYBIN="${RUNTIME_DIR}/${PY_IN_RUNTIME}"
# Which machine built the cached runtime. A runtime of the other architecture still IMPORTS
# everything under Rosetta, so the dep check alone would keep an arm64 runtime in an x64 app.
STAMP="${RUNTIME_DIR}/.bundle-target"
TARGET="$(uname -s)-$(uname -m)"

# What a cached runtime must IMPORT to be trusted. Most of these are imported lazily, so a
# runtime missing one boots fine and fails at first use:
#   - claude_agent_sdk (pip: claude-agent-sdk) — chat, setup and the rulebook scan on a
#     Claude subscription; mcp — the SDK's client side, imported directly by llm_core.
#   - playwright, and the Chromium under pw-browsers/ — chat's PDF. One without the other
#     fails just as hard, so BOTH gate.
#   - psycopg2, pymysql — a workflow's database steps (one per engine file under
#     integrations.database); pypdf, openpyxl, docx — chat uploads.
#   - websockets — the box agent's channel (services/host_agent/channel.py, at import).
# The second line is the server itself (services/backend/requirements-desktop.txt): what
# `config.settings_desktop` imports at boot, the celery/redis packages its modules import
# without ever starting, and faster_whisper — voice input. Settings are configured (empty)
# first: django-ninja reads them at import and raises without any.
# Last, the SDK: the version cli_versions.env pins, and WITHOUT its bundled claude — the app
# ships one claude, build/claude-cli/bin's, which is on every child's PATH.
DROP_SDK_CLI="${REPO_ROOT}/infra/scripts/drop_sdk_bundled_cli.sh"
verify_runtime() {
  "$PYBIN" -c "import anthropic,httpx,requests,claude_agent_sdk,mcp,playwright,psycopg2,pymysql,pypdf,openpyxl,docx,websockets; print('deps OK')" \
    && "$PYBIN" -c "from django.conf import settings; settings.configure(); import django,ninja,corsheaders,${PY_SERVER},celery,redis,django_celery_beat,django_celery_results,decouple,cryptography,faster_whisper; print('backend deps OK')" \
    && [ -n "$(ls -d "$PW_BROWSERS_DIR"/chromium*/ 2>/dev/null)" ] \
    && bash "$DROP_SDK_CLI" "$PYBIN" --check
}

# Fast path: a cached runtime is only trusted if it actually IMPORTS all agentic
# deps. A stale cache (e.g. predating claude-agent-sdk) FAILS here and falls through
# to a full rebuild — it must never ship UNVERIFIED.
if [ -x "$PYBIN" ] && [ "${FORCE_BUNDLE:-0}" != "1" ]; then
  if [ "$(cat "$STAMP" 2>/dev/null)" != "$TARGET" ]; then
    echo "cached py-runtime was built for $(cat "$STAMP" 2>/dev/null || echo 'an unknown target'), not $TARGET — rebuilding it" >&2
  elif verify_runtime; then
    echo "py-runtime already present at $PYBIN and passes dep verification; skipping (set FORCE_BUNDLE=1 to force rebuild)"
    exit 0
  fi
  echo "cached py-runtime at $PYBIN FAILED dep verification — rebuilding it" >&2
fi

rm -rf "$RUNTIME_DIR"
mkdir -p "$BUILD_DIR"

if [ ! -f "$TARBALL" ]; then
  echo "Downloading $ASSET ..."
  curl -fL -o "$TARBALL" "$URL"
fi

TEMP_DIR="${BUILD_DIR}/.extract.$$"
rm -rf "$TEMP_DIR"
mkdir -p "$TEMP_DIR"
trap 'rm -rf "$TEMP_DIR"' EXIT

echo "Extracting ..."
tar -xzf "$TARBALL" -C "$TEMP_DIR"
mv "$TEMP_DIR/python" "$RUNTIME_DIR"

echo "Installing deps into bundled runtime ..."
"$PYBIN" -m pip install --upgrade pip
# ONE resolve: the backend's desktop file (the runner and the *_core packages import nothing
# it does not already name), plus the two packages no requirements file names — playwright
# (services/llm_core/browser.py; hosted renders in a sidecar image) and websockets
# (services/host_agent, which has no requirements file of its own).
"$PYBIN" -m pip install \
  -r "${REPO_ROOT}/services/backend/requirements-desktop.txt" \
  playwright websockets
bash "$DROP_SDK_CLI" "$PYBIN"

# Install the headless-shell Chromium ONLY (not full chromium, not firefox/webkit)
# into the BUNDLED browsers dir so it ships in the .dmg and the packaged app never
# touches the user's ~/.cache. llm_core/browser.py does exactly `chromium.launch(headless=
# True)`, which this Playwright resolves to chrome-headless-shell — so the ~190MB
# shell is all we need; the ~344MB full Chromium would be dead weight. Downloads the
# build for this machine, the same one the bundled CPython above is for.
echo "Installing bundled Chromium (headless shell) into ${PW_BROWSERS_DIR} ..."
rm -rf "$PW_BROWSERS_DIR"
# Playwright picks the arm64 build on any Apple-chip Mac, Rosetta included, so the x64 leg
# names its platform: "mac<N>" without "-arm64", N as Playwright itself computes it.
if [ "$TARGET" = "Darwin-x86_64" ] && [ "$(sysctl -n sysctl.proc_translated 2>/dev/null)" = 1 ]; then
  # The table's file moves between releases (server/utils/hostPlatform.js, then coreBundle.js in 1.64).
  PW_LIB="$("$PYBIN" -c 'import os, playwright; print(os.path.join(os.path.dirname(playwright.__file__), "driver/package/lib"))')"
  LAST="$(grep -rhoE 'LAST_STABLE_MACOS_MAJOR_VERSION = [0-9]+' "$PW_LIB" | head -1 | grep -oE '[0-9]+$' || true)"
  [ -n "$LAST" ] || { echo "Error: cannot read Playwright's macOS version table under $PW_LIB"; exit 1; }
  # Playwright's own mapping: Darwin 20-24 = macOS 11-15, Darwin 25+ = macOS release+1, capped.
  DARWIN="$(uname -r | cut -d. -f1)"
  if [ "$DARWIN" -lt 25 ]; then MAC=$(( DARWIN - 9 )); else MAC=$(( DARWIN + 1 )); fi
  [ "$MAC" -le "$LAST" ] || MAC="$LAST"
  export PLAYWRIGHT_HOST_PLATFORM_OVERRIDE="mac$MAC"
fi
PLAYWRIGHT_BROWSERS_PATH="$PW_BROWSERS_DIR" "$PYBIN" -m playwright install chromium-headless-shell

echo "Verifying ..."
# Hard-fail the build (set -e) if the freshly-built runtime is missing any
# agentic-critical dep — a stale/incomplete runtime can never ship.
verify_runtime
echo "$TARGET" > "$STAMP"

echo "Bundled python ready: $PYBIN ($TARGET)"
