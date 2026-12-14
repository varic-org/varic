#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────
# PREFLIGHT — the verification gate. Golden journeys that must pass before a
# release. DISTINCT from release.sh: this only VERIFIES
# (runs the real stack and checks outcomes); it ships nothing.
#
#   infra/scripts/preflight.sh
#
# "Done" must mean RAN AND PASSED — not "the code looks right". Each check boots
# the real local stack against a throwaway fixture repo and asserts OUTCOMES (which
# branch moved, which tickets ran), never `200 OK`. Any red => exit 1 => do not ship.
# See docs/private/VERIFICATION_GATE_PLAN.md.
#
# Checks:
#   - requirement registry audit         STRICT bookkeeping: docs/requirements/* vs the real
#                                        tests (blessed req <-> live test). Human-accepted gaps
#                                        (`gap_accepted:` in the shard) pass; NEW gaps block.
#   - API surface                        STATIC, over /api/devtools AND /api/agent/workflow:
#                                        every path the frontend calls exists on the backend,
#                                        and so does every runner endpoint docs/CONTRACT.md
#                                        names. Catches the endpoint nobody served — invisible
#                                        to lint/typecheck/build. Response SHAPE is not
#                                        compared here.
#   - live database engines          the integrations executor against a real Postgres /
#                                        MySQL (test_gate.py skips these two by name)
#   - runtime seam batch                 runner + llm_core runtime modules in ONE process
#                                        (catches the two-import-spellings defect)
#   - desktop-profile backend e2e        the Django backend as the app starts it (SQLite, no
#                                        Postgres/Redis/celery): classic run, kill -9, upgrade
#   - real-stack BROWSER e2e (R20-R23)   headless Chromium on the backend-served SPA
#                                        (needs playwright + chromium + a built
#                                        apps/frontend/dist; missing deps go RED)
#   - desktop suite + backend smoke      the shell's own tests, then the shell starting its
#                                        backend and running a ticket without Electron
#
# ── UNIT SUITES LIVE IN test_gate.py, NOT HERE ─────────────────────────────
# infra/scripts/test_gate.py DISCOVERS every hermetic suite (runner, llm_core, the *_core
# packages, infra/scripts/tests, the Django apps on Postgres and SQLite) and holds the
# failing set against infra/scripts/known_failures.txt. It is the `tests` CI job, and the
# release gate runs it beside this file. A hermetic unit module named here would only run
# twice, so none is.
#
# WHAT STAYS HERE: only what needs the stack, a browser, JS, or a deliberate single-process
# batch — the static registry/API checks, the real-stack golden journeys, the live database
# engines, the runtime seam batch, the browser gates, the npm suites, the icon checks, and
# the one Python package test_gate.py has no suite for (agents_core). A requirement is gated
# by either file (gate_audit.py).
#
# Emergency bypass: SKIP_PREFLIGHT=1 (release.sh honors it too). Not recommended.
# Python: set PREFLIGHT_PY=/path/to/python (needs django/gunicorn/httpx/requests),
# else auto-detects ~/.varic-venv, then ./.venv, then python3.
# ──────────────────────────────────────────────────────────────────────────
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

# ── resolve a python that has the backend deps ──────────────────────────────
have_deps() { "$1" -c 'import django,gunicorn,httpx,requests' >/dev/null 2>&1; }
PY=""
for cand in "${PREFLIGHT_PY:-}" "$HOME/.varic-venv/bin/python" "$ROOT/.venv/bin/python" python3; do
  [ -n "$cand" ] || continue
  if have_deps "$cand"; then PY="$cand"; break; fi
done
if [ -z "$PY" ]; then
  echo "✗ preflight: no python with the backend deps (django/gunicorn/httpx/requests)." >&2
  echo "  set PREFLIGHT_PY=/path/to/venv/bin/python, or SKIP_PREFLIGHT=1 to bypass (not recommended)." >&2
  exit 1
fi
echo "preflight: python => $PY"

# ── the interpreter must be one CI actually tests ───────────────────────────
# WHY THIS IS A HARD GATE AND NOT A WARNING. On 2026-08-27 a py3.14 venv produced ~20
# minutes of scattered red — `cloud workflow API + cancel + skills`, `cloud resolves models
# per vendor`, and others with nothing in common — every one of them ending in
# `AttributeError: 'super' object has no attribute 'dicts'` inside django/test/client.py's
# store_rendered_templates. Django's test client is not 3.14-compatible, and it only fires
# when a test LOGS AN ERROR, so the failures land on unrelated journeys and read as product
# breakage. The gate's whole job is to answer "is this shippable"; an answer that is red for
# a reason that has nothing to do with the code is worse than no answer, because someone
# eventually bypasses the gate to get past it.
#
# CI pins 3.12 (.github/workflows/ci.yml). Anything newer is untested here, so it fails
# fast and says why rather than being discovered 20 minutes in.
py_ver_ok() {
  "$1" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] <= (3, 13) else 1)' 2>/dev/null
}
for named in PY BACKEND_PY; do
  cand=""
  [ "$named" = "PY" ] && cand="$PY" || cand="${BACKEND_PY:-}"
  [ -n "$cand" ] || continue
  if ! py_ver_ok "$cand"; then
    actual="$("$cand" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || echo unknown)"
    echo "✗ preflight: $named is Python $actual, which CI does not test (it pins 3.12)." >&2
    echo "  Django's test client is not 3.14-compatible — store_rendered_templates does" >&2
    echo "  super().dicts, which raises AttributeError whenever a test logs an ERROR. That" >&2
    echo "  paints unrelated journeys red and tells you nothing about your code." >&2
    # The knob is not always the variable's own name: $PY is RESOLVED (venv, .venv, python3)
    # and is overridden by PREFLIGHT_PY. Printing "PY=..." would be advice that does nothing.
    knob="$named"; [ "$named" = "PY" ] && knob="PREFLIGHT_PY"
    echo "  Point it at a 3.12/3.13 venv:  $knob=/path/to/venv/bin/python" >&2
    echo "  Deliberately testing a new interpreter? PREFLIGHT_ALLOW_ANY_PY=1" >&2
    [ "${PREFLIGHT_ALLOW_ANY_PY:-0}" = "1" ] || exit 1
    echo "  PREFLIGHT_ALLOW_ANY_PY=1 — continuing on an untested interpreter." >&2
  fi
done

export PYTHONPATH="services"
export PYTHONWARNINGS="ignore::ResourceWarning"
# A project with no credential now REFUSES rather than borrowing the machine's own
# Claude login — that silent borrow is how a credential-less project ran happily on
# a developer's personal session and would have failed for the first time on a
# customer's machine. This gate boots a local stack whose fixture projects have no
# credentials by design, so it opts into the dev ambient path explicitly.
#
# The refusal itself is proven by targeted unit tests that UNSET this
# (runner/tests/test_claude_auth.py::NoCredentialIsARefusalTest), so opting in here keeps
# the gate runnable without weakening the thing it is guarding.
export VARIC_ALLOW_AMBIENT_AUTH=1

FAILED=0
run() {  # run <label> <cmd...>
  local label="$1"; shift
  echo ""
  echo "── $label ───────────────────────────────────────────────"
  if "$@"; then echo "✓ $label"; else echo "✗ $label"; FAILED=1; fi
}

# Requirement-registry audit — bookkeeping, NOT a test run. Cross-checks docs/requirements/*
# against the real tests (every blessed requirement has a live, preflight-executed test; every
# journey test has a requirement; the generated index/ledger are not stale). STRICT with a
# ratchet: gaps a human explicitly accepted in the shard (`gap_accepted:`) are tolerated; any
# NEW ungated requirement, orphan test, or bookkeeping issue is RED and blocks.
run "requirement registry audit (strict, ratcheted)"  "$PY" infra/scripts/gate_audit.py --check --strict

# `apps/frontend` is compiled once and served by the one backend on both profiles, so a path
# the UI calls and nothing serves ships a button that 404s with CI green, because
# lint/typecheck/build cannot see a runtime 404. Static and sub-second. Covers /api/devtools +
# /api/agent/workflow, and the runner endpoints docs/CONTRACT.md names.
run "API surface: every path the UI and the runner call exists on the backend"  "$PY" infra/scripts/check_api_parity.py

# services/agents_core is not a test_gate.py suite, so this line is its only gate.
run "only ready sandboxed agents see the browser tool" "$PY" -m unittest \
  agents_core.tests.test_agents_browser

# The database executor against a REAL Postgres (R383). `integrations/database/tests/test_live.py` proves what
# the backend asks a driver to do; only a server proves the feature: the read-only session
# refusing an INSERT, `run_write` committing so a SECOND connection sees it, the 500-row cap
# over real rows, a wrong password refused with a sentence that does not echo it
# (BUILDING_SMART_FEATURES R1's driver twin). Takes the CI service container from
# POSTGRES_HOST/PORT like backend_tests.sh, else boots a throwaway cluster with
# initdb/pg_ctl, else goes RED with an install hint — never a skip. Excluded from
# test_gate.py's discovery by name for the same reason the browser gates are.
run "database nodes against a real Postgres (R383)"  "$PY" -m unittest integrations.database.tests.test_live_postgres
# The SECOND engine against a REAL MySQL 8 (R385): the same proof, engine for engine — the
# read-only transaction refusing every write shape, `SET TRANSACTION READ WRITE` refused
# inside it, a multi-statement string refused whole, a commit a second connection sees, the
# row cap, the timeout on both sides, a wrong password that names nothing. MySQL has no
# `initdb`, so the server is the compose one (`docker compose up -d mysql`, 127.0.0.1:3307)
# or MYSQL_HOST/MYSQL_PORT — and when nothing answers this line SKIPS with its reason, the
# node pattern below, because a laptop without docker would otherwise fail every preflight.
if "$PY" -c 'from integrations.database import _mysql_harness as h; raise SystemExit(0 if h.reachable() else 1)' 2>/dev/null; then
  run "database nodes against a real MySQL 8 (R385)"  "$PY" -m unittest integrations.database.tests.test_live_mysql
else
  echo "  SKIP database nodes against a real MySQL 8 (R385) — nothing answers on the MySQL the harness resolves (docker compose up -d mysql → 127.0.0.1:3307, or export MYSQL_HOST/MYSQL_PORT)"
fi
# Multi-runtime seam (QM_ADOPTION_PLAN). test_gate.py runs these modules too, but one
# package per process; here they run as ONE batch on purpose: split into separate
# processes they hid a real defect where the two import spellings produced two adapter
# registries.
# runner.test_runtime_dispatch was 930 lines and is now topic modules (route / outcome /
# refusal) over a leaf harness. All are listed because this batch names its modules rather
# than discovering them: a sibling left out stops being gated while the step stays green.
# test_codex_routing and test_codex_runner were over the ceiling too and are now topic
# FAMILIES; the same rule applies, so every sibling is enumerated — a line naming a module
# that no longer exists keeps passing and stops checking.
run "runtime seam + adapters + dispatch"  "$PY" -m unittest \
  runner.tests.test_runtime runner.tests.test_runtime_codex \
  runner.tests.test_runtime_pi runner.tests.test_runtime_pi_spawn runner.tests.test_runtime_pi_hosted \
  runner.tests.test_runtime_dispatch_route runner.tests.test_runtime_dispatch_outcome \
  runner.tests.test_runtime_dispatch_refusal \
  runner.tests.test_claude_auth runner.tests.test_memory_bench \
  llm_core.runtime.tests.test_tape llm_core.runtime.tests.test_tape_completion \
  llm_core.harnesses.codex.tests.test_codex_runner_contract \
  llm_core.harnesses.codex.tests.test_codex_runner_spawn \
  llm_core.harnesses.codex.tests.test_codex_runner_replay \
  llm_core.harnesses.codex.tests.test_codex_events \
  llm_core.harnesses.tests.test_vendor_auth_copy
# The classic journey on every AI that is not Claude (ANY_MODEL_PLAN slice 10, R596): ChatGPT on
# codex, Gemini on pi and the user's own server on both wires, setup -> ticket -> scan, no
# model spent. About a minute a cell.
run "real-stack any-model e2e (ChatGPT, Gemini, own server on both wires)"  "$PY" -m unittest \
  infra.scripts.journeys.test_e2e_desktop_any_model
# The classic journey on the Django backend's desktop profile,
# started as the app starts it (`gunicorn -c config/gunicorn_desktop.py`, SQLite, no
# Postgres/Redis/celery). A local project created from a folder, a stored subscription token,
# the rulebook learned from that folder on a feature branch with uncommitted work (nothing under
# it changes; a runner killed mid-scan is queued again), one ticket to `done` with the real
# runner and the stub worker -- with the ambient-login escape UNSET, so the stored token is
# what ran it -- then SIGTERM and gone inside 5 seconds.
run "desktop-profile backend e2e (local project, rulebook from the folder, stored subscription token, clean quit)"  \
  env -u VARIC_ALLOW_AMBIENT_AUTH "$PY" "$ROOT/infra/scripts/e2e_desktop_backend.py"
# The same server across a kill -9: a workflow committed but not started runs exactly once
# after the next boot; one killed mid-step is `failed` with "Interrupted by an app restart"
# in the database and through the web API, and is never run a second time.
run "desktop-profile backend e2e (kill -9: queued work runs once, nothing is left saying running)"  \
  "$PY" "$ROOT/infra/scripts/e2e_desktop_durability.py"
# G10. The upgrade path: an older schema is copied then migrated and still has its project; a
# newer one is refused in one sentence with the database byte-identical.
run "desktop-profile backend e2e (upgrade: older data is backed up then migrated, newer data is refused)"  \
  "$PY" "$ROOT/infra/scripts/e2e_desktop_upgrade.py"
# R5, R6 on the same stack: a ticket made from a workstream's chat runs on the WORKSTREAM's
# branch and leaves no per-job branch; Ship moves the default branch to the workstream's tip.
run "real-stack STREAM e2e (Journeys 5/6: run, ship)"  "$PY" -m unittest \
  infra.scripts.journeys.test_e2e_desktop_stream

# Real-BROWSER gate (R20-R23): boots the backend serving the BUILT frontend
# same-origin and drives headless Chromium (Playwright) through Home / omnibox /
# preview-handover / pinning. Deps are a HARD gate — missing playwright, chromium
# or dist goes RED with an install hint, never a silent skip.
# MISSING **OR STALE**. The staleness half was absent until 2026-09-24 and that made every
# browser gate below blind on any machine that had ever built the SPA once: `dist/` is a build
# artifact, gitignored, and NOTHING in a checkout, a pull or a branch switch touches it. So the
# gate served whatever was last built there and reported on THAT app.
#
# It cost a deploy the day it was found — the gate drove a day-old bundle that still had a page
# the merge had deleted, so it went red about a UI that no longer existed. That direction is the
# lucky one. The dangerous one is a stale dist that still holds the last PASSING build: the gate
# then goes green over a regression, and green is the answer nobody investigates.
#
# CI never saw any of this. Its container has no `dist` at all, so the missing-branch built every
# time and the gate was honest there — the same host-dependence trap as
# `.claude/references/a-gate-must-not-depend-on-the-host.md`, wearing different clothes.
#
# Compared by MTIME against every source that ends up in the bundle — the SPA's own tree, its
# HTML entry and vite config, and packages/ui, which it imports and which changes often. `-quit`
# stops at the first newer file: this runs on every preflight, so it is a stat walk, not a scan.
spa_is_stale() {
  local dist="$ROOT/apps/frontend/dist/index.html"
  [ -f "$dist" ] || return 0
  local newer
  newer="$(find \
    "$ROOT/apps/frontend/src" \
    "$ROOT/apps/frontend/index.html" \
    "$ROOT/apps/frontend/vite.config.js" \
    "$ROOT/packages/ui/src" \
    -newer "$dist" -print -quit 2>/dev/null)"
  [ -n "$newer" ]
}

browser_gate() {
  local dist="$ROOT/apps/frontend/dist"
  if spa_is_stale; then
    if command -v node >/dev/null 2>&1 && [ -d "$ROOT/node_modules" ]; then
      if [ -f "$dist/index.html" ]; then
        echo "browser gate: frontend dist is STALE — rebuilding (npm run build -w apps/frontend)"
      else
        echo "browser gate: frontend dist missing — building (npm run build -w apps/frontend)"
      fi
      (cd "$ROOT" && npm run build -w apps/frontend) || return 1
    else
      echo "✗ browser gate: no usable apps/frontend/dist — run: npm ci && npm run build -w apps/frontend"
      return 1
    fi
  fi
  if ! "$PY" -c 'import playwright' >/dev/null 2>&1; then
    echo "✗ browser gate: playwright missing — run: $PY -m pip install playwright && $PY -m playwright install chromium"
    return 1
  fi
  if ! "$PY" -c '
import os, sys
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    sys.exit(0 if os.path.exists(p.chromium.executable_path) else 1)
' >/dev/null 2>&1; then
    echo "✗ browser gate: chromium browser missing — run: $PY -m playwright install chromium"
    return 1
  fi
  "$PY" -m unittest infra.scripts.journeys.test_browser_streams
}
run "real-stack BROWSER e2e (R20-R23: Home, omnibox, preview handover, pinning)" browser_gate

# R248: the extension's toolbar PNGs are DERIVED FILES, rendered from
# packages/ui/src/assets/brand/varic-mark.svg. Committed binaries nothing re-derives are
# binaries on trust: the brand moves, the vector is updated, and four stale PNGs keep shipping
# with nothing anywhere going red. This re-renders them and diffs the bytes.
#
# It sits AFTER browser_gate deliberately — it needs the same playwright + chromium, and
# browser_gate is where a missing one is reported with an install hint. Its own vitest
# counterpart (manifestPolicy.test.ts) covers the failure that is worse and cheaper to catch —
# a manifest naming a file that is absent or the wrong size, which Chrome answers with a silent
# grey puzzle piece — so this line is only ever about drift from the vector.
run "extension icons re-render from the brand vector (R248)" \
  "$PY" "$ROOT/infra/scripts/gen_extension_icons.py" --check
run "desktop app icon re-renders from the brand vector" \
  "$PY" "$ROOT/infra/scripts/gen_desktop_icon.py" --check
run "web favicons re-render from the brand vector" \
  "$PY" "$ROOT/infra/scripts/gen_web_favicons.py" --check

# Same stack, same dep checks (browser_gate above already ran them, and a failure
# there stops this from being reached), driving Settings → Harness: the list is on
# the pane, and a pick is a DRAFT until Save. Kept as its own `run` line so the
# harness journey names itself in the output instead of hiding inside the streams
# gate's tally.
harness_settings_gate() {
  "$PY" -m unittest infra.scripts.journeys.test_browser_harness_settings
}
run "real-stack BROWSER e2e (R110: harness list on the pane, pick is a draft until Save)" harness_settings_gate

# Same stack again, driving the WORKFLOW CANVAS (R162): the two gestures a builder is
# useless without — drag a step onto another to link them, and fan one step out to
# several. Both were disabled by a single prop and a single `!hasOut` gate, and both
# read as correct in the source, so only a real pointer drag can tell. It saves and
# re-reads the definition, because a canvas that looks right and persists a chain is
# the failure this exists to catch.
# Split by behaviour across three modules (canvas gestures / what a step declares / what a
# run costs). One invocation, so _canvas_fixture boots the stack once for all three. Named
# rather than discovered on purpose: gate_audit.py proves a requirement is gated by finding
# its module NAMED here, so a glob would silently un-gate every shard that links to them.
workflow_canvas_gate() {
  "$PY" -m unittest \
    infra.scripts.journeys.test_browser_workflow_canvas \
    infra.scripts.journeys.test_browser_workflow_contracts \
    infra.scripts.journeys.test_browser_workflow_run \
    infra.scripts.journeys.test_browser_workflow_sources
}
run "real-stack BROWSER e2e (R162-R166: drag-to-connect, fan-out, readable links, stable layout, reachable controls, declared shape)" workflow_canvas_gate

# Same stack again, driving Plan mode (CHAT_MODES_V1_PLAN §5/§12, R140): the created-plan
# card must render IDENTICALLY from the live done frame and from the reloaded varic-plan
# fence (two decoders, one UI), arming Plan must swap chip→pill→placeholder and back with a
# NAMED remove control, Build must refuse-with-a-reason while the editor is dirty, and the
# pane must stay readable — computed colors, AA contrast and a distinguishable hover — in
# BOTH color modes. Its own `run` line for the same reason the harness gate has one.
plan_mode_gate() {
  "$PY" -m unittest infra.scripts.journeys.test_browser_plan_card \
    infra.scripts.journeys.test_browser_plan_failures \
    infra.scripts.journeys.test_browser_plan_review \
    infra.scripts.journeys.test_browser_plan_theming
}
run "real-stack BROWSER e2e (R140: plan card live==reloaded, armed pill, dirty Build, both modes)" plan_mode_gate

# The written cases (e2e/cases/*.csv) as Playwright tests (e2e/specs/*.spec.ts) on the generic
# engine packages/e2e-engine (@playwright/test underneath), on the desktop profile's web UI with
# fake AI: no model is spent and nothing leaves the machine. Each worker boots its own app, so
# tests get fresh data per worker. `@smoke` is every PR's set; the report (results.json by case,
# events.jsonl, the HTML report, a trace per failure) lands in e2e/.out/<run>/. The browser is
# installed for @playwright/test's own pin (a no-op when the image already holds that build).
e2e_engine_suite() {
  (cd "$ROOT/packages/e2e-engine" && npx vitest run)
}
run "e2e engine suite (fake model wires, reporter events + results, lanes, init, a real run)" e2e_engine_suite
e2e_smoke_gate() {
  npx playwright install chromium >/dev/null &&
    env PATH="$(dirname "$PY"):$PATH" E2E_DIST="$ROOT/apps/frontend/dist" \
      npx playwright test -c "$ROOT/e2e/playwright.config.ts" --grep @smoke
}
run "e2e smoke (written cases as Playwright tests, fake AI)" e2e_smoke_gate

# Same stack again, driving the Integrations page (R382): three groups, one door each, no
# catalog. `Add MCP server` saves a row that lands under Sources; on the harness's LOCAL
# project `Add database` opens the Postgres form and a save lands a row under Databases as
# `name · Postgres` — the database executor runs on both planes since 2026-09-18 (R383), so
# the door does too. Rows are read back over the API, never from the DOM.
integrations_gate() {
  "$PY" -m unittest infra.scripts.journeys.test_browser_integrations
}
run "real-stack BROWSER e2e (R382: one door per group, the Databases door on a local project)" integrations_gate

if command -v node >/dev/null 2>&1; then
  # The WHOLE desktop suite, not just spawnargs. It used to be one file, which meant
  # the shell's secret sealing, IPC surface and git-repo handling were unguarded here
  # even though preflight is what release.sh and CI both run. Cheap (~7s) and it is
  # the only gate those files have.
  run "desktop suite (runner env parity, the backend adapter, IPC surface)" \
    bash -c "cd '$ROOT/apps/desktop' && npm test"
  # THE FRONTEND HAS AN npm SUITE TOO, and nothing ran it. `apps/frontend/test/` holds the
  # chat trace's pairing/settling logic — out-of-order tool results paired by hint rather
  # than recency, a hint never reaching across a round boundary, stop settling as stopped
  # instead of failed, cloud-vs-local delta coalescing. Nine tests, ~70ms, green, and
  # completely unguarded: preflight ran the DESKTOP npm suite and stopped there. Same shape
  # as the R138 comment above ("this suite existed for months and nothing ran it") and as
  # R144/R145 — found while working out how to test R138's trace claims, 2026-08-17.
  run "frontend suite (chat trace pairing + settling, R138)" \
    bash -c "cd '$ROOT/apps/frontend' && npm test"
  # G10. The app's backend as the shell starts it, without Electron: the real adapter, the real
  # supervisor, the real backend and runner, one ticket to done, and everything it started
  # gone afterwards. The packaged import layout is `backend_packaged.test.js` in the desktop
  # suite above.
  run "the desktop shell starts its backend and runs a ticket (smoke, no Electron)" \
    env VARIC_BACKEND_PYTHON="${BACKEND_PY:-$PY}" node "$ROOT/apps/desktop/scripts/smoke_backend.js"
  # apps/extension is a STANDALONE package with its own lockfile, so its deps are only
  # present after `npm ci --prefix apps/extension` (README first-time setup). Skipped
  # loudly rather than failing for anyone who has not run it — but not discovered either:
  # test_gate.py has no npm/JS suite kind, so this hand-written line is the ONLY path the
  # extension's vitest suite has into CI. Same shape as the desktop line above.
  #
  # THE SKIP USED TO BE THE ONLY BRANCH CI EVER TOOK. The preflight job ran the root
  # `npm ci` (workspaces only) and never `npm ci --prefix apps/extension`, so this
  # directory never existed there and every one of these tests ran NOWHERE — including the
  # ones covering the token-boundary guard, the single structural control keeping the
  # extension's credential out of the customer's page. ci.yml now installs the package
  # explicitly in both the preflight and frontend jobs; keep those steps and this guard
  # together, or the line goes back to being decorative.
  if [ -d "$ROOT/apps/extension/node_modules" ]; then
    run "extension suite (packet envelope, token boundary, panel recovery, MV3 permissions)" \
      bash -c "cd '$ROOT/apps/extension' && npm test"
  else
    echo "  SKIP extension suite — run: npm ci --prefix apps/extension"
  fi
else
  echo "⚠ preflight: node not found — skipping the desktop suite"
fi

# One line a contributor can paste into the PR template, and a maintainer can read at a glance:
# verdict, the commit it ran on (+dirty when the tree had uncommitted changes), when. Not proof —
# the maintainers' pipeline runs the gate again on import — but it says which bytes were tried.
SUMMARY_SHA=$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)
[ -z "$(git -C "$ROOT" status --porcelain 2>/dev/null)" ] || SUMMARY_SHA="$SUMMARY_SHA+dirty"
SUMMARY_WHEN=$(date -u +%Y-%m-%dT%H:%MZ)
echo ""
if [ "$FAILED" -ne 0 ]; then
  echo "✗ PREFLIGHT FAILED — do not ship. Fix the red check above."
  echo "preflight: FAIL $SUMMARY_SHA $SUMMARY_WHEN"
  exit 1
fi
echo "✓ PREFLIGHT PASSED — all golden journeys green."
echo "preflight: PASS $SUMMARY_SHA $SUMMARY_WHEN"
