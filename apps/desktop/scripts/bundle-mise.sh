#!/bin/bash
# Bundle mise into desktop/build/mise/ (shipped as Resources/mise via extraResources).
#
# WHY: setup installs the language runtimes a repository declares (R743) -- Varic's own pre-step,
# never the agent -- into ~/Library/Application Support/varic-runtimes, and it does that with
# mise used as a fetch-and-verify engine only (services/setup_engine/runtime_install.py).
# lib/backend/children.js hands the box agent this binary as VARIC_MISE_BIN. It is deliberately
# NOT on any child's PATH: nothing but the pre-step runs it.
#
# The pin is $MISE_VERSION from infra/scripts/cli_versions.env, the one the boxes install. The
# binary (on Windows the zip) is checked against the sha256 pinned for it there, never against
# a SHASUMS from the same release; runtime_install.py checks the binary again before each run.
# Invoked by electron-builder beforePack (scripts/before-pack.js) and dev.sh; runnable directly.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="$(dirname "$SCRIPT_DIR")"
. "$(dirname "$(dirname "$DESKTOP_DIR")")/infra/scripts/cli_versions.env"

OUT_DIR="${DESKTOP_DIR}/build/mise"
STAGE_DIR="${DESKTOP_DIR}/build/mise-download"
RELEASE="https://github.com/jdx/mise/releases/download/v${MISE_VERSION}"

case "$(uname -s)" in
  Darwin) OS=darwin; ASSET_OS=macos; EXE="" ;;
  Linux) OS=linux; ASSET_OS=linux; EXE="" ;;
  MINGW*|MSYS*|CYGWIN*) OS=windows; ASSET_OS=windows; EXE=".exe" ;;
  *) echo "Error: no mise build for $(uname -s)"; exit 1 ;;
esac
case "$(uname -m)" in
  arm64|aarch64) ARCH=arm64 ;;
  x86_64|amd64) ARCH=x64 ;;
  *) echo "Error: no mise build for $(uname -m)"; exit 1 ;;
esac
PIN_SUFFIX="$(echo "${OS}_${ARCH}" | tr '[:lower:]' '[:upper:]')"
case "$OS" in
  linux) ASSET="mise-v${MISE_VERSION}-linux-${ARCH}-musl" ;;
  windows) ASSET="mise-v${MISE_VERSION}-windows-${ARCH}.zip" ;;
  *) ASSET="mise-v${MISE_VERSION}-${ASSET_OS}-${ARCH}" ;;
esac

sha() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | awk '{print $1}'; else shasum -a 256 "$1" | awk '{print $1}'; fi
}

check() {  # file, pin variable
  local want="${!2:-}" have
  have="$(sha "$1")"
  if [ -z "$want" ] || [ "$want" != "$have" ]; then
    echo "Error: $(basename "$1") does not match $2 in cli_versions.env (want ${want:-none}, got $have)"
    exit 1
  fi
}

BIN="$OUT_DIR/mise$EXE"
EXE_PIN="MISE_SHA256_$PIN_SUFFIX"
[ "$OS" = windows ] && EXE_PIN="MISE_EXE_SHA256_$PIN_SUFFIX"
if [ "${FORCE_BUNDLE:-0}" != 1 ] && [ -f "$BIN" ] && [ "$(sha "$BIN")" = "${!EXE_PIN:-}" ]; then
  echo "mise $MISE_VERSION already present at $OUT_DIR; set FORCE_BUNDLE=1 to rebuild"
  exit 0
fi

# Windows runners may lack unzip (2026-12-11: GitHub's image dropped it); PowerShell always has
# Expand-Archive.
unzip_here() {  # archive -- unpacked into the current directory
  if command -v unzip >/dev/null 2>&1; then
    unzip -q "$1"
  else
    powershell.exe -NoProfile -NonInteractive -Command \
      "\$ErrorActionPreference='Stop'; Expand-Archive -LiteralPath '$1' -DestinationPath . -Force"
  fi
}

rm -rf "$STAGE_DIR" "$OUT_DIR"
mkdir -p "$STAGE_DIR" "$OUT_DIR"
echo "Downloading $ASSET (mise $MISE_VERSION) ..."
curl -fsSL -o "$STAGE_DIR/$ASSET" "$RELEASE/$ASSET"
check "$STAGE_DIR/$ASSET" "MISE_SHA256_$PIN_SUFFIX"
if [ "$OS" = windows ]; then
  (cd "$STAGE_DIR" && unzip_here "$ASSET")
  mv "$STAGE_DIR/mise/bin/mise.exe" "$BIN"
else
  mv "$STAGE_DIR/$ASSET" "$BIN"
fi
chmod 0755 "$BIN"
check "$BIN" "$EXE_PIN"
# Run once from an empty folder with nothing from this machine: the version it reports.
rm -rf "$STAGE_DIR" && mkdir -p "$STAGE_DIR"
ver="$(cd "$STAGE_DIR" && env -i PATH=/usr/bin HOME="$STAGE_DIR" "$BIN" --version </dev/null 2>/dev/null | head -1 || true)"
rm -rf "$STAGE_DIR"
case " $ver " in
  *" $MISE_VERSION "*) echo "Bundled mise ready: $BIN ($ver)" ;;
  *) echo "Error: clean-PATH version check of mise failed. Got: $ver"; exit 1 ;;
esac
