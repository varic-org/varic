#!/bin/bash
# Bundle the Anthropic claude CLI (native standalone binary) into
# desktop/build/claude-cli/. `npm install @anthropic-ai/claude-code` ships a
# wrapper whose postinstall copies the platform-native, self-contained Mach-O
# executable over bin/claude.exe — no Node runtime is required to run it.
# We copy that binary out to bin/claude (the shim the runner invokes via PATH).
# Invoked by electron-builder beforePack (see before-pack.js) and runnable directly.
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

# The pin is $CLAUDE_VERSION from infra/scripts/cli_versions.env — the file every plane reads,
# so desktop, cloud and boxes run one claude. It must accept the runner's exact invocation:
#   claude -p <prompt> --model <m> --bare --tools '' --output-format stream-json \
#          --verbose --dangerously-skip-permissions
# and read ANTHROPIC_API_KEY (apiKeySource=ANTHROPIC_API_KEY).
. "$(dirname "$(dirname "$DESKTOP_DIR")")/infra/scripts/cli_versions.env"

BUILD_DIR="${DESKTOP_DIR}/build"
CLI_DIR="${BUILD_DIR}/claude-cli"
# The SHIPPED bin dir is SHARED with bundle-codex.sh (extraResources ships the whole
# dir, and lib/spawnargs.js prepends it to every child's PATH). So neither script may
# own it: staging happens in a scratch dir this script alone controls, and only the
# finished binary is placed into bin/. This script used to `rm -rf $CLI_DIR`, which
# silently deleted the sibling's codex on any FORCE_BUNDLE rebuild.
STAGE_DIR="${BUILD_DIR}/claude-stage"
BIN_DIR="${CLI_DIR}/bin"
# Windows executes by EXTENSION, not by content. A PE image staged here as `claude`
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

SHIM="${BIN_DIR}/claude${EXE}"
# Which machine staged it, kept beside (not in) the shipped bin/. An arm64 binary still
# answers --version under Rosetta, so the version check alone would ship it in an x64 app.
STAMP="${BUILD_DIR}/claude-cli/.bundle-target-claude"
TARGET="$(uname -s)-$(uname -m)"
NATIVE="${STAGE_DIR}/node_modules/@anthropic-ai/claude-code/bin/claude.exe"

# The fast path trusts a staged binary only at the pin: a bump must restage it, never ship
# the old one because a file of that name already exists.
if [ -x "$SHIM" ] && [ "${FORCE_BUNDLE:-0}" != "1" ] && [ "$(cat "$STAMP" 2>/dev/null)" = "$TARGET" ]; then
  case " $(cd /tmp && clean_env_run "$SHIM" --version 2>&1 || true) " in
    *" ${CLAUDE_VERSION} "*) echo "claude $CLAUDE_VERSION already present at $SHIM; set FORCE_BUNDLE=1 to rebuild"; exit 0 ;;
  esac
  echo "claude at $SHIM is not $CLAUDE_VERSION — restaging"
fi

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR" "$BIN_DIR"

cat > "${STAGE_DIR}/package.json" <<EOF
{
  "name": "varic-claude-bundle",
  "version": "1.0.0",
  "private": true,
  "dependencies": {
    "@anthropic-ai/claude-code": "${CLAUDE_VERSION}"
  }
}
EOF

echo "Installing @anthropic-ai/claude-code@${CLAUDE_VERSION} ..."
( cd "$STAGE_DIR" && npm install --no-audit --no-fund )

# An Intel build on an Apple Silicon runner runs under Rosetta. There install.cjs picks the
# darwin-arm64 binary (the x64 one needs AVX, which Rosetta does not emulate) — a package npm
# never fetched for an x64 install — and leaves its "not installed" placeholder in claude.exe.
# The x64 app needs the x64 binary, so take it from its own package.
TRANSLATED="$(sysctl -n sysctl.proc_translated 2>/dev/null || echo 0)"
if [ "$TARGET" = "Darwin-x86_64" ]; then
  NATIVE="${STAGE_DIR}/node_modules/@anthropic-ai/claude-code-darwin-x64/claude"
fi

if [ ! -x "$NATIVE" ]; then
  echo "Error: native claude binary not found at $NATIVE (postinstall did not run?)."
  exit 1
fi

copy_exe "$NATIVE" "$SHIM"
chmod +x "$SHIM"

# Drop an extensionless leftover from before the `.exe` rename. It is a few hundred MB
# of binary that Windows cannot exec and extraResources would ship anyway, and leaving
# it means `bin/` holds two copies of the same CLI where only one can ever run.
#
# NOT the binary just staged. Git Bash answers for `claude` with `claude.exe` when no file has the
# bare name: `[ -f bin/claude ]` is true and `rm bin/claude` deletes `claude.exe`. That removed the
# CLI one line after staging it, on the first Windows build that ran. `-ef` is "the same
# file": only a real second file goes.
if [ -n "$EXE" ] && [ -f "${BIN_DIR}/claude" ] && [ ! "${BIN_DIR}/claude" -ef "$SHIM" ]; then rm -f "${BIN_DIR}/claude"; fi

if [ "$TARGET" = "Darwin-x86_64" ] && [ "$TRANSLATED" = 1 ]; then
  # Under Rosetta the x64 binary cannot run (AVX), so check what it is instead: an x86_64
  # Mach-O from the pinned package. A real Intel Mac runs it.
  PKG_VER="$(node -p "require('${STAGE_DIR}/node_modules/@anthropic-ai/claude-code-darwin-x64/package.json').version")"
  # `file`, not lipo: lipo needs the Xcode command line tools, which a runner may not have.
  KIND="$(file -b "$SHIM" 2>/dev/null || true)"
  if [ "$PKG_VER" != "$CLAUDE_VERSION" ] || [ "$KIND" != "Mach-O 64-bit executable x86_64" ]; then
    echo "Error: expected an x86_64 claude $CLAUDE_VERSION, got package $PKG_VER, '$KIND'"
    exit 1
  fi
  rm -rf "$STAGE_DIR"
  echo "$TARGET" > "$STAMP"
  echo "Bundled claude ready: $SHIM ($CLAUDE_VERSION, $TARGET; not run: Rosetta lacks AVX)"
  exit 0
fi

echo "Verifying bundled claude runs with a clean PATH (no system node/claude) ..."
VER="$(clean_env_run "$SHIM" --version 2>&1 || true)"
case " $VER " in
  *" $CLAUDE_VERSION "*) ;;
  *)
    echo "Error: clean-PATH version check failed. Got: $VER"
    exit 1
    ;;
esac

rm -rf "$STAGE_DIR"
echo "$TARGET" > "$STAMP"
echo "Bundled claude ready: $SHIM ($VER, $TARGET)"
