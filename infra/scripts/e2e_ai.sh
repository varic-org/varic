#!/usr/bin/env bash
# AI testing on a Varic PR — Stage 1 of docs/AI_TESTING_PLAN.md (R698).
#
#   1. the AI writer adds tests for what the PR changes in the UI (e2e/specs/ai-*.spec.ts),
#      each one run for real and kept only if it passes;
#   2. the whole e2e suite runs (no AI in the run);
#   3. if it is red, the AI fixer sorts each failure: an out-of-date test is repaired and
#      re-run, a real bug stays red;
#   4. e2e/.out/ai/ holds ai-report.md (the PR comment), ai-report.json (the trial's numbers)
#      and tests.patch (the new and fixed tests, for the tests PR).
#
# Runs where preflight runs (CI: `preflight-docker.sh --run "bash infra/scripts/e2e_ai.sh"`).
# The model is E2E_AI_BASE_URL / E2E_AI_API_KEY / E2E_AI_MODEL; with none, or with it down, the
# writer and fixer say so in the report and the result is the plain e2e run's.
# Exit 1 when a failure remains that is not a repaired out-of-date test.
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
BASE="${E2E_AI_BASE_REF:-origin/main}"
CONFIG="$ROOT/e2e/playwright.config.ts"
AI="$ROOT/e2e/.out/ai"
RUN="$ROOT/e2e/.out/ai-run"
PY="${PREFLIGHT_PY:-${BACKEND_PY:-python3}}"
rm -rf "$AI" "$RUN"
mkdir -p "$AI"

# The boot's python (backend deps) first on PATH; one UI build shared by every run below.
export PATH="$(dirname "$(command -v "$PY")"):$PATH"
export E2E_DIST="$ROOT/apps/frontend/dist"
[ -d "$E2E_DIST" ] || npm run build -w apps/frontend
npx playwright install chromium >/dev/null

engine() { npx e2e-engine "$@" --config "$CONFIG" --ai-out "$AI" --base "$BASE" --head "${E2E_AI_HEAD_REF:-HEAD}"; }

echo "==> AI writer (base $BASE)"
engine write

echo "==> e2e suite"
E2E_OUT="$RUN" npx playwright test -c "$CONFIG"
SUITE=$?

if [ "$SUITE" != "0" ] && [ -f "$RUN/results.json" ]; then
  echo "==> AI fixer"
  engine fix --failed "$RUN"
fi

# New and repaired tests (and any new written cases) as one patch for the tests PR.
git add -N e2e/specs e2e/cases 2>/dev/null
git diff -- e2e/specs e2e/cases > "$AI/tests.patch"

echo "==> report"
npx e2e-engine report --ai-out "$AI" --failed "$RUN"
