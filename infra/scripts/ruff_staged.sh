#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────
# The Python half of the pre-commit hook, driven by lint-staged (see the
# "lint-staged" block in the root package.json). Receives staged file paths
# as arguments.
#
# --force-exclude is REQUIRED, not decorative: lint-staged names files
# explicitly, and without this flag ruff would lint paths that pyproject.toml
# excludes on purpose (generated model_catalog_gen.py copies, migrations, the
# bundled CPython under apps/desktop/build).
#
# This FAILS when ruff is missing rather than skipping. A gate that quietly
# passes when its tool is absent is the same defect as a skipped required
# check — it reads green while checking nothing.
# ──────────────────────────────────────────────────────────────────────────
set -euo pipefail

if ! command -v ruff >/dev/null 2>&1; then
  echo "✗ ruff is not on your PATH, so the Python half of pre-commit cannot run." >&2
  echo "  Install it:  pip install -r requirements-dev.txt   (or: pipx install ruff)" >&2
  exit 1
fi

[ "$#" -eq 0 ] && exit 0

ruff check --force-exclude "$@"
ruff format --check --force-exclude "$@"
