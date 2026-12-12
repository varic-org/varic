#!/bin/bash
# Bundle the pi CLI into desktop/build/pi-cli/ (shipped as Resources/pi-cli via extraResources;
# lib/spawnargs.js childPath puts that dir on every child's PATH, after claude-cli/bin).
#
# WHY: a project on the user's own server runs its tickets on pi (services/runner/runtime/pi.py),
# and agents run on it too. Without it on the machine those fail with "'pi' not found".
#
# WHY A RELEASE ARCHIVE AND NOT npm: the npm package is a Node program that needs Node >= 22.19,
# which the app does not ship. Upstream publishes a self-contained build per platform
# (pi-<os>-<arch>.tar.gz / .zip, a compiled binary plus the assets it reads beside itself:
# theme/, assets/, photon_rs_bg.wasm, ...), so the whole folder is staged, checked against the
# sha256 pinned for that archive in cli_versions.env (never a SHA256SUMS from the same
# release, which whoever could swap the archive could swap too), and run once with a clean PATH.
#
# The pin is $AGENT_PI_VERSION from infra/scripts/cli_versions.env -- the one the boxes' agent
# CLIs and the agent sandbox image install -- so every plane runs the same pi. A bump means
# re-recording services/runner/tests/fixtures/pi_<version>_*.jsonl.
#
# pi's `grep` and `find` tools run ripgrep (rg) and fd, which pi looks for in its own bin dir and
# then on PATH. Varic runs it with PI_OFFLINE=1, so it never downloads them: both are staged here
# beside pi (on every child's PATH), at $AGENT_RG_VERSION / $AGENT_FD_VERSION, checked against
# their pinned sha256 the same way. Without them every grep and find call fails.
# Invoked by electron-builder beforePack (scripts/before-pack.js) and dev.sh; runnable directly.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="$(dirname "$SCRIPT_DIR")"
. "$(dirname "$(dirname "$DESKTOP_DIR")")/infra/scripts/cli_versions.env"

BUILD_DIR="${DESKTOP_DIR}/build"
OUT_DIR="${BUILD_DIR}/pi-cli"               # the SHIPPED dir (extraResources)
STAGE_DIR="${BUILD_DIR}/pi-download"        # download scratch, not shipped
RELEASE="https://github.com/earendil-works/pi/releases/download/v${AGENT_PI_VERSION}"

case "$(uname -s)" in
  Darwin) OS=darwin; EXT=tar.gz; EXE="" ;;
  Linux) OS=linux; EXT=tar.gz; EXE="" ;;
  MINGW*|MSYS*|CYGWIN*) OS=windows; EXT=zip; EXE=".exe" ;;
  *) echo "Error: no pi build for $(uname -s)"; exit 1 ;;
esac
case "$(uname -m)" in
  arm64|aarch64) ARCH=arm64 ;;
  x86_64|amd64) ARCH=x64 ;;
  *) echo "Error: no pi build for $(uname -m)"; exit 1 ;;
esac
ARCHIVE="pi-${OS}-${ARCH}.${EXT}"
case "$OS" in darwin) TRIPLE=apple-darwin ;; linux) TRIPLE=unknown-linux-musl ;; windows) TRIPLE=pc-windows-msvc ;; esac
[ "$ARCH" = arm64 ] && CPU=aarch64 || CPU=x86_64
PIN_SUFFIX="$(echo "${OS}_${ARCH}" | tr '[:lower:]' '[:upper:]')"

clean_version() {  # name -- its --version first line, run with nothing from this machine's PATH
  if [ -n "$EXE" ]; then
    env -i SYSTEMROOT="${SYSTEMROOT:-C:\Windows}" PATH="/c/Windows/system32" "$OUT_DIR/$1$EXE" --version </dev/null 2>&1 | head -1 || true
  else
    (cd /tmp && env -i PATH=/usr/bin "$OUT_DIR/$1" --version </dev/null 2>&1 | head -1 || true)
  fi
}

fetch() {  # url, dest, pin variable -- refuses an archive off its pinned sha256
  local want="${!3:-}" have
  curl -fsSL -o "$2" "$1"
  if command -v sha256sum >/dev/null 2>&1; then
    have="$(sha256sum "$2" | awk '{print $1}')"
  else
    have="$(shasum -a 256 "$2" | awk '{print $1}')"
  fi
  if [ -z "$want" ] || [ "$want" != "$have" ]; then
    echo "Error: $(basename "$2") does not match $3 in cli_versions.env (want ${want:-none}, got $have)"
    exit 1
  fi
}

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

unpack() {  # archive -- into $STAGE_DIR
  if [ "$EXT" = zip ]; then
    (cd "$STAGE_DIR" && unzip_here "$1")
  else
    tar -xzf "$STAGE_DIR/$1" -C "$STAGE_DIR"
  fi
}

check_version() {  # name, version
  local ver
  # An Intel build on an Apple Silicon runner runs under Rosetta, which cannot run pi's x64
  # binary (it needs AVX). The archive already matched its pinned sha256, so check the
  # binary's architecture instead of running it.
  if [ "$PIN_SUFFIX" = DARWIN_X64 ] && [ "$(sysctl -n sysctl.proc_translated 2>/dev/null)" = 1 ]; then
    [ "$(file -b "$OUT_DIR/$1$EXE" 2>/dev/null)" = "Mach-O 64-bit executable x86_64" ] \
      || { echo "Error: $OUT_DIR/$1$EXE is not an x86_64 binary"; exit 1; }
    echo "Bundled $1 ready: $OUT_DIR/$1$EXE ($2, x86_64; not run under Rosetta)"
    return 0
  fi
  ver="$(clean_version "$1")"
  case " $ver " in
    *" $2 "*) ;;
    *) echo "Error: clean-PATH version check of $1 failed. Got: $ver"; exit 1 ;;
  esac
  echo "Bundled $1 ready: $OUT_DIR/$1$EXE ($ver)"
}

stage_pi() {
  rm -rf "$STAGE_DIR" "$OUT_DIR"
  mkdir -p "$STAGE_DIR"
  echo "Downloading $ARCHIVE (pi $AGENT_PI_VERSION) ..."
  fetch "$RELEASE/$ARCHIVE" "$STAGE_DIR/$ARCHIVE" "AGENT_PI_SHA256_$PIN_SUFFIX"
  # Every archive but Windows' holds one top-level `pi/` folder: the binary and its assets.
  unpack "$ARCHIVE"
  # The Windows zip has no top-level folder: pi.exe and its assets sit at its root.
  if [ ! -d "$STAGE_DIR/pi" ] && [ -f "$STAGE_DIR/pi$EXE" ]; then
    mkdir "$STAGE_DIR/.pi"
    find "$STAGE_DIR" -mindepth 1 -maxdepth 1 ! -name .pi ! -name "$ARCHIVE" -exec mv {} "$STAGE_DIR/.pi/" \;
    mv "$STAGE_DIR/.pi" "$STAGE_DIR/pi"
  fi
  if [ ! -x "$STAGE_DIR/pi/pi$EXE" ]; then
    echo "Error: no pi/pi$EXE in $ARCHIVE (upstream layout changed)"
    exit 1
  fi
  # Docs and examples are for people reading the source, and the app ships neither.
  rm -rf "$STAGE_DIR/pi/docs" "$STAGE_DIR/pi/examples" "$STAGE_DIR/pi/CHANGELOG.md"
  mv "$STAGE_DIR/pi" "$OUT_DIR"
  rm -rf "$STAGE_DIR"
  check_version pi "$AGENT_PI_VERSION"
}

stage_tool() {  # name, version, release url dir, archive stem, pin prefix
  local name="$1" ver="$2"
  case " $(clean_version "$name") " in
    *" $ver "*) echo "$name $ver already present at $OUT_DIR"; return 0 ;;
  esac
  rm -rf "$STAGE_DIR"
  mkdir -p "$STAGE_DIR"
  echo "Downloading $4.$EXT ($name $ver) ..."
  fetch "$3/$4.$EXT" "$STAGE_DIR/$4.$EXT" "${5}_SHA256_$PIN_SUFFIX"
  # One top-level folder named after the archive, the binary in it.
  unpack "$4.$EXT"
  if [ ! -x "$STAGE_DIR/$4/$name$EXE" ]; then
    echo "Error: no $4/$name$EXE in $4.$EXT (upstream layout changed)"
    exit 1
  fi
  mv -f "$STAGE_DIR/$4/$name$EXE" "$OUT_DIR/$name$EXE"
  rm -rf "$STAGE_DIR"
  check_version "$name" "$ver"
}

# FORCE_BUNDLE restages pi, and with it the whole dir: rg and fd follow.
if [ "${FORCE_BUNDLE:-0}" != 1 ] && [[ " $(clean_version pi) " == *" $AGENT_PI_VERSION "* ]]; then
  echo "pi $AGENT_PI_VERSION already present at $OUT_DIR; set FORCE_BUNDLE=1 to rebuild"
else
  stage_pi
fi
stage_tool rg "$AGENT_RG_VERSION" "https://github.com/BurntSushi/ripgrep/releases/download/$AGENT_RG_VERSION" \
  "ripgrep-$AGENT_RG_VERSION-$CPU-$TRIPLE" AGENT_RG
stage_tool fd "$AGENT_FD_VERSION" "https://github.com/sharkdp/fd/releases/download/v$AGENT_FD_VERSION" \
  "fd-v$AGENT_FD_VERSION-$CPU-$TRIPLE" AGENT_FD
