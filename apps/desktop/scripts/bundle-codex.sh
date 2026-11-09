#!/bin/bash
# Bundle the OpenAI codex CLI into desktop/build/claude-cli/bin/codex.
#
# WHY THE SAME DIR AS CLAUDE: that directory is already shipped via
# extraResources and already PREPENDED to every child's PATH (lib/spawnargs.js
# childPath), and main.js codexCmd() already looks for `codex` beside the bundled
# `claude`. Dropping the binary there needs no packaging change — the wiring was
# written for it, only the binary was missing.
#
# WHY IT HAS TO BE BUNDLED AT ALL: `codex login` is what captures a ChatGPT
# subscription, so without the CLI the desktop app's one-click "Connect ChatGPT"
# fails with a spawn error and no route to fixing it. It worked in development
# only because the developer's machine happened to have codex on PATH.
#
# `npm install @openai/codex` gives a NODE shim (bin/codex.js) that re-spawns a
# platform-native binary from a vendored subpackage. We copy the NATIVE binary
# out, because the packaged app must not depend on the user having node. It is
# self-contained but for ONE sibling: `codex-code-mode-host`, which codex spawns from
# its own dir for every tool call. Without it each call fails ("failed to spawn
# code-mode host … No such file or directory") while the turn still reports success,
# so the host is staged beside codex and both are checked below. The rest of the
# vendor dir is optional: codex-path/rg (the model's shell falls back to grep) and
# codex-resources/ (voice, zsh).
# Invoked by electron-builder beforePack (scripts/before-pack.js), runnable directly.
set -euo pipefail

# Copy an executable the macOS-correct way. `cp` has been observed to produce a
# byte-identical binary that the kernel then SIGKILLs (exit 137) on exec, while
# `ditto` — which preserves the full metadata an executable carries — yields a
# working copy from the same source. Falls back to cp off macOS.
copy_exe() {
  if command -v ditto >/dev/null 2>&1; then ditto "$1" "$2"; else cp "$1" "$2"; fi
}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="$(dirname "$SCRIPT_DIR")"

# The pin is $CODEX_VERSION from infra/scripts/cli_versions.env — the file every plane reads,
# so desktop and the cloud runner drive the SAME codex. Codex ships weekly minors and two
# of our adapter's bugs were version-specific (0.144.5 rejects `--ask-for-approval`; an
# inherited stdin makes `exec` hang), so a bump must re-run the C1 suppression check —
# docs/private/QM_SLICE_8_CODEX.md §5.
. "$(dirname "$(dirname "$DESKTOP_DIR")")/infra/scripts/cli_versions.env"

BUILD_DIR="${DESKTOP_DIR}/build"
STAGE_DIR="${BUILD_DIR}/codex-cli"          # npm install scratch, not shipped
BIN_DIR="${BUILD_DIR}/claude-cli/bin"       # the SHIPPED bin dir (extraResources)
# Windows executes by EXTENSION, not by content. A PE image staged here as `codex`
# passes every check in this script — Git Bash execs it happily — and then fails at
# spawn time inside the app with ENOENT, because Node's CreateProcess resolves the
# image by its suffix. The bundle looked complete to `dev.sh`, to the `-x` test and to
# hostenv's existence guard, and was unusable by the only thing that mattered. So the
# staged name carries `.exe` on Windows and nothing elsewhere; hostenv.bundledCmd
# looks under the same suffix.
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*) EXE=".exe" ;;
  *) EXE="" ;;
esac

# The "clean PATH" the verification below needs is not the same environment on both
# platforms: a Windows binary needs SystemRoot and system32 on PATH or it cannot load
# its own DLLs, so stripping the env to PATH=/usr/bin — correct on macOS/Linux — makes
# a perfectly self-contained binary look broken.
clean_env_run() {
  if [ -n "$EXE" ]; then
    env -i SYSTEMROOT="${SYSTEMROOT:-C:\Windows}" PATH="/c/Windows/system32" "$@"
  else
    env -i PATH=/usr/bin "$@"
  fi
}

SHIM="${BIN_DIR}/codex${EXE}"
HOST="${BIN_DIR}/codex-code-mode-host${EXE}"
# Which machine staged it, kept beside (not in) the shipped bin/. An arm64 binary still
# answers --version under Rosetta, so the version check alone would ship it in an x64 app.
STAMP="${BUILD_DIR}/claude-cli/.bundle-target-codex"
TARGET="$(uname -s)-$(uname -m)"

# The fast path trusts a staged binary only at the pin, with its host beside it and staged on
# this machine: a bump (or a bin dir staged before the host was) must restage, never ship
# what is already there.
if [ -x "$SHIM" ] && [ -x "$HOST" ] && [ "${FORCE_BUNDLE:-0}" != "1" ] && [ "$(cat "$STAMP" 2>/dev/null)" = "$TARGET" ]; then
  case " $(cd /tmp && clean_env_run "$SHIM" --version 2>&1 || true) " in
    *" ${CODEX_VERSION} "*) echo "codex $CODEX_VERSION already present at $SHIM; set FORCE_BUNDLE=1 to rebuild"; exit 0 ;;
  esac
  echo "codex at $SHIM is not $CODEX_VERSION — restaging"
fi

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR" "$BIN_DIR"

cat > "${STAGE_DIR}/package.json" <<EOF
{
  "name": "varic-codex-bundle",
  "version": "1.0.0",
  "private": true,
  "dependencies": {
    "@openai/codex": "${CODEX_VERSION}"
  }
}
EOF

echo "Installing @openai/codex@${CODEX_VERSION} ..."
( cd "$STAGE_DIR" && npm install --no-audit --no-fund --silent )

# The platform subpackage installed for THIS build host, e.g.
#   node_modules/@openai/codex-darwin-arm64/vendor/aarch64-apple-darwin/bin/codex
# Found by search rather than by mapping platform+arch ourselves: npm installed
# exactly the one that matches this host, so whatever is here IS the right one,
# and the layout can change upstream without silently bundling nothing.
#
# BOTH NAMES, because the binary is `codex` on macOS/Linux and `codex.exe` on Windows
#   node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe
# and a `-name codex` that matched only the first is why Windows reported "no native
# codex binary … upstream layout changed" over an install that had the binary sitting
# right there.
NATIVE="$(find "${STAGE_DIR}/node_modules/@openai" -type f -perm -u+x \
            \( -name 'codex' -o -name 'codex.exe' \) -path '*/bin/*' 2>/dev/null | head -1)"

if [ -z "$NATIVE" ] || [ ! -x "$NATIVE" ]; then
  echo "Error: no native codex binary under ${STAGE_DIR}/node_modules/@openai."
  echo "       (upstream layout changed, or this platform has no prebuilt binary)"
  exit 1
fi

NATIVE_HOST="$(dirname "$NATIVE")/codex-code-mode-host${EXE}"
if [ ! -x "$NATIVE_HOST" ]; then
  echo "Error: no codex-code-mode-host beside $NATIVE (upstream layout changed)."
  exit 1
fi

copy_exe "$NATIVE" "$SHIM"
copy_exe "$NATIVE_HOST" "$HOST"
chmod +x "$SHIM" "$HOST"

# Drop an extensionless leftover from before the `.exe` rename. It is a few hundred MB
# of binary that Windows cannot exec and extraResources would ship anyway, and leaving
# it means `bin/` holds two copies of the same CLI where only one can ever run.
#
# NOT the binary just staged. Git Bash answers for `codex` with `codex.exe` when no file has the
# bare name: `[ -f bin/codex ]` is true and `rm bin/codex` deletes `codex.exe`. That removed the
# CLI one line after staging it, on the first Windows build that ran. `-ef` is "the same
# file": only a real second file goes.
if [ -n "$EXE" ] && [ -f "${BIN_DIR}/codex" ] && [ ! "${BIN_DIR}/codex" -ef "$SHIM" ]; then rm -f "${BIN_DIR}/codex"; fi
if [ -n "$EXE" ] && [ -f "${BIN_DIR}/codex-code-mode-host" ] && [ ! "${BIN_DIR}/codex-code-mode-host" -ef "$HOST" ]; then rm -f "${BIN_DIR}/codex-code-mode-host"; fi

echo "Verifying bundled codex runs with a clean PATH (no system node/codex) ..."
VER="$(cd /tmp && clean_env_run "$SHIM" --version 2>&1 || true)"
case " $VER " in
  *" $CODEX_VERSION "*) ;;
  *)
    echo "Error: clean-PATH version check failed. Got: $VER"
    echo "       The binary is not self-contained — it likely needs its vendored"
    echo "       siblings (codex-path/, codex-resources/) copied alongside it."
    exit 1
    ;;
esac

# The host has no --version; --help exiting 0 under the same clean env proves it runs.
if ! (cd /tmp && clean_env_run "$HOST" --help >/dev/null 2>&1); then
  echo "Error: $HOST does not run with a clean PATH — every codex tool call would fail."
  exit 1
fi

rm -rf "$STAGE_DIR"
echo "$TARGET" > "$STAMP"
echo "Bundled codex ready: $SHIM ($VER, $TARGET) + $HOST"
