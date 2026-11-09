#!/usr/bin/env bash
# Build the box host-agent bundle `/box/install.sh` fetches, into <out-dir>/varic-host.tar.gz.
#
#   bash infra/scripts/box_bundle.sh .box-releases               # the dev stack's front door
#   RUNNER_VERSION=<sha> bash infra/scripts/box_bundle.sh /box   # Dockerfile.web, no checkout
#
# The host agent the control plane was built with, so a box always runs the agent its server
# serves. The repo is private, so a box cannot pull it from GitHub. The runner rides along
# (tickets and scans run on the box), with its personas and the units the installer lays down,
# plus RUNNER_VERSION: an archive is not a checkout, so the installer cannot ask git which
# commit it is. VERSION (the repo root's: the release this server is) rides beside it, so the
# box reports the release it was built with. Written then renamed, so a box mid-download never reads half a file.
#
# In a checkout it archives HEAD (`git archive`); with no checkout (the web image's build
# context has no .git) it archives what git would track of the same paths, and takes
# RUNNER_VERSION from the environment. ONE builder for both, so the bundle a local box downloads is the one uat serves.
#
# What it carries is the IMPORT CLOSURE, not a wish list: llm_core imports credentials_core,
# integrations and plans_core, so they ride along (the agent's pyproject and the installer's
# RUNNER_PKGS name the same set). box_bundle_smoke.sh proves it on a clean ubuntu:22.04.
# No `tests/`: they carry fake-token fixtures and nothing on a customer's box runs them.
set -euo pipefail
# macOS tar would otherwise add an AppleDouble ._ file beside each one (local_box.sh runs here on a Mac).
export COPYFILE_DISABLE=1

OUT="${1:?usage: box_bundle.sh <out-dir>}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=box_code_paths.sh
. "$ROOT/infra/scripts/box_code_paths.sh"
mkdir -p "$OUT"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
# .env* and *.log: secret- and data-shaped names no box needs, which .gitignore does not all
# name (`.env.local` is not ignored), refused in both modes so the two stay one list.
# shellcheck disable=SC2206  # BOX_CODE_PATHS is a word list
paths=($BOX_CODE_PATHS .claude/agents ':(exclude,glob)**/tests/**' ':(exclude,glob)**/.env*'
  ':(exclude,glob)**/*.log')
if git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1; then
  tree=HEAD
  git -C "$ROOT" rev-parse HEAD > "$TMP/RUNNER_VERSION"
else
  printf '%s\n' "${RUNNER_VERSION:?no checkout here: set RUNNER_VERSION to the commit being bundled}" \
    > "$TMP/RUNNER_VERSION"
  # No checkout: index the tree in a throwaway repo, so git's own ignore rules (every .gitignore
  # in the tree) decide what ships, as they decided what HEAD tracks. A plain tar of the tree
  # carries whatever lies there: runner metrics, .pytest_cache, a local .env. An untracked file
  # no .gitignore names still ships: the release images build from a clean checkout in CI.
  export GIT_DIR="$TMP/index.git" GIT_WORK_TREE="$ROOT"
  git init -q
  git add -- "${paths[@]}"
  tree="$(git write-tree)"
fi
cp "$ROOT/VERSION" "$TMP/VERSION"
git -C "$ROOT" archive --format=tar "$tree" -- "${paths[@]}" > "$TMP/varic-host.tar"
tar -rf "$TMP/varic-host.tar" -C "$TMP" RUNNER_VERSION VERSION
gzip -c "$TMP/varic-host.tar" > "$OUT/varic-host.tar.gz.tmp"
mv "$OUT/varic-host.tar.gz.tmp" "$OUT/varic-host.tar.gz"
