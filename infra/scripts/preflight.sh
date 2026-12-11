#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────
# PREFLIGHT — the verification gate. Golden journeys + key regression suites
# that must pass before a release. DISTINCT from release.sh: this only VERIFIES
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
#   - workstream tests                   F16 stamping + claim-by-stream   [hard gate]
#   - runner ship/merge tests            F10 local ship, F17 ship misreport,
#                                        + build-gate skip when npm is off the PATH
#                                        (packaged-desktop stripped-GUI-PATH regression)
#   - desktop-profile backend e2e        the Django backend as the app starts it (SQLite, no
#                                        Postgres/Redis/celery): classic run, kill -9, upgrade
#   - real-stack BROWSER e2e (R20-R23)   headless Chromium on the backend-served SPA
#                                        (needs playwright + chromium + a built
#                                        apps/frontend/dist; missing deps go RED)
#   - desktop suite + backend smoke      the shell's own tests, then the shell starting its
#                                        backend and running a ticket without Electron
#
# ── THIS FILE IS NO LONGER THE ONLY TEST GATE ──────────────────────────────
# infra/scripts/test_gate.py DISCOVERS every hermetic suite (`unittest discover` over
# runner, llm_core, the *_core packages, infra/scripts, plus the Django
# apps) and holds the failing set against infra/scripts/known_failures.txt. It runs as the
# `tests` job in CI on every pull request.
#
# WHY IT EXISTS: this file names each module on its own `run` line. Nothing here discovers
# anything, so a module nobody named was never executed and the gate stayed green either
# way — on 2026-08-20 that was 49 of 126 local-plane modules and 55 of 70 Django modules,
# hiding 136 failing tests and one module that had not been importable since 2026-08-03.
#
# WHAT STAYS HERE: the real-stack golden journeys — booting the backend and runner against a
# fixture repo, driving headless Chromium, asserting which branch moved. Those cannot be
# discovered and this file remains their home. Most `run` lines below are ALSO covered by
# test_gate.py; a requirement is gated by either (gate_audit.py).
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
# EVERY gate in infra/scripts/tests, not just the parity checker's own. This line read
# `-p 'test_check_*.py'` and so ran three of seven modules: `test_image_libs.py` (the gate that
# catches a `services/*` package missing from the backend image — the bug that left
# `/setup/record/` 500ing for as long as the feature existed) and both refactor guards were
# never executed by anything, in preflight or in CI. A gate nothing runs is a comment.
run "gates that guard the gates (image libs, celery queues, API surface, sizes, refactor guards, docs/preflight/source-path/image contracts, catalog lockstep, runner contract surface)" \
  "$PY" -m unittest discover -s infra/scripts/tests -p 'test_*.py'

# The catalog read from the resolution and exposure sides. The `--check` subprocess and the
# golden values (`test_model_catalog_lockstep`) run with the gates above.
run "model catalog (resolution + exposure; lockstep runs with the gates above)"  "$PY" -m unittest \
  llm_core.catalog.tests.test_model_catalog_resolve \
  llm_core.catalog.tests.test_model_catalog_exposure

# R355. The other half of the line above: the rows are selectable, and a turn that SELECTS one
# has to run there. Both defects this pins resolved the right model and then executed it on the
# Claude SDK anyway — a workflow agent step with no tools (which reported `status: done` with a
# stub and `latency_ms: 0`) and the Extract button (which spent the Anthropic key on a thread
# the user held on their own box). Neither is visible to the catalog suites above: they read the
# checked-in JSON, and this is about which WIRE carries a turn.
run "a turn runs on the model the user picked, or refuses (R355)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_utility_vendor devtools.tests.test_cloud_endpoint_dial

# GAP R357 (one-backend): "a server that answers tool calls in prose is refused by name" has no
# test on this backend; the tools-run half is below.
run "a turn that needs tools runs with them (R357)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_agent_vendor_rounds devtools.tests.test_chat_vendor_rounds

# R365, the REPLY side of the same wire. A reply that is all budget and no answer, a tool call
# with no `id`, a 200 that is not JSON, a 400 on a forced shape — each was met on a real server
# during the endpoint planning round and each used to come out as '' (chat persisted it, the
# node said done) or as a traceback local chat never caught. Measured: qwen3:8b at 4096 thinks
# for the whole budget and writes nothing, and the body said `max_tokens` the whole time.
run "a reply from a connected server is read for what it says (R365)"  "$PY" -m unittest \
  llm_core.providers.tests.test_messages_wire_honesty

# R366 + R367, the endpoint plan's Phase 1. The connect now MEASURES per model — served
# window, tools, what the server accepts, how much the model needs — and every request on
# the owned loop budgets against that window with the prompt subtracted (vLLM refuses
# otherwise; four invented constants deleted). Measured on the real Ollama, llama.cpp on the
# same GGUF, and DeepSeek before these lines were written; the fixtures pin the shapes.
run "a connected server is measured at connect, per model, never refused (R366)"  "$PY" -m unittest \
  credentials_core.tests.test_compat
run "every request on the owned loop carries a budget derived from the window (R367)"  "$PY" -m unittest \
  llm_core.tests.test_budget

# R368 — effort per SURFACE, rendered from the catalog ladder. Chat's own dial now reaches
# the owned loop; extract and workflow steps run low; OpenAI's tool round keeps `none`
# because the wire 400s otherwise (re-measured 2026-09-18).
run "thinking effort is chosen per surface and rendered from the catalog (R368)"  "$PY" -m unittest \
  llm_core.tests.test_effort

# R369 — two wires, one connection. A plain vllm/llama-server/MLX/LM Studio box (chat
# completions only) used to be refused with "put a proxy in front"; the connect now detects
# the wire (Messages first, the other only on 404/405), records it, and the runtime dispatches
# on it. Proven on MLX before these lines were written; the fixtures pin the shapes.
run "two wires, one connection — detected, never chosen (R369)"  "$PY" -m unittest \
  llm_core.providers.tests.test_second_wire \
  credentials_core.tests.test_second_wire_probe

# R354, the CLOUD twin of the line above — and mostly the other half of it. Both planes now
# build these rows from one `llm_core.endpoint_rows.rows_from`, so the listing is shared code
# rather than a mirror; what is NOT shared, and what this gate is really for, is that every
# cloud surface the picker can hand one of these ids to refuses it BY NAME. An `endpoint/` id
# is in no checked-in catalog, so every cloud gate that asks "is there a row for this" says
# nothing — and the id reaches the Anthropic client on the user's own key.
run "a connected server's models are selectable on the cloud, and refused by name (R354)"  "$ROOT/infra/scripts/backend_tests.sh" devtools.tests.test_endpoint_catalog_overlay
run "email sends through Resend or any SMTP provider; Resend wins when both (R737)"  "$ROOT/infra/scripts/backend_tests.sh" devtools.tests.test_mailer
run "a project chooses API key or Claude subscription, and the runner is served that choice"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_model_access devtools.tests.test_model_access_store
# The desktop profile reads a local project's folder in-process, through the box agent's own
# executor. The folder is the one a person works in: reads must show it as it is now, never
# change it, and never reach `.git` -- under any spelling, or by way of a repo config that
# names commands. The executor half is shared with the cloud box, so it is named here too.
run "a local project's folder is read as it is, never changed"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_box_inproc devtools.tests.test_local_box
run "the code reader never reaches .git and runs nothing a repo's config names"  "$PY" -m unittest \
  host_agent.tests.test_executor_dotgit host_agent.tests.test_executor_evil_config
# A local project is answered where its folder is (`local_box.runs_here`): the checklist, the
# runner pane and the rulebook scan read this computer, and its hosted twin keeps every refusal
# it has today, to the byte. The scan itself runs in the person's own folder, so the runner half
# compares every byte under it -- `.git` included -- before and after.
run "a local project's checklist and rulebook read this computer; its hosted twin is unchanged"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_runs_here devtools.tests.test_runs_here_2
run "a rulebook scan of the user's own folder switches no branch and writes nothing"  "$PY" -m unittest \
  runner.tests.test_scan_local_repo
# Background work on the desktop runs on threads of the one server process, which the app
# SIGKILLs five seconds after asking it to quit. Every task leaves a row; the next boot
# settles what the last process was holding -- runs what never started, fails what was
# mid-flight, and fails every workflow run still saying "running". Unreachable on hosted.
run "after a restart nothing says running that is not"  "$ROOT/infra/scripts/backend_tests.sh" \
  core.tests.test_boot_sweep core.tests.test_background core.tests.test_task_first_import
# The desktop backend has one fixed user, signed in by the app with the token it started the
# server with. On hosted that route does not exist; these modules assert each half on the
# profile they are booted with, and the SQLite lane (test_gate `django-sqlite`) runs the other.
run "the local backend answers only the app that started it"  "$ROOT/infra/scripts/backend_tests.sh" \
  core.tests.test_local_session core.tests.test_desktop_data_dir
run "a request that loses the wait for the one writer gets 503 JSON, and the holder is named"  "$ROOT/infra/scripts/backend_tests.sh" \
  core.tests.test_desktop_http core.tests.test_txwatch
# The desktop backend serves the app's own interface and tells the app which projects run on
# this computer; hosted does neither. Deleting such a project queues nothing for "This
# computer" and leaves the folder byte-for-byte. The tether is what ends the server when the
# app that started it is gone.
run "the desktop backend serves the interface, and only from inside the dist; hosted serves none"  "$ROOT/infra/scripts/backend_tests.sh" \
  core.tests.test_desktop_spa devtools.tests.test_local_host
run "a deleted local project leaves its folder alone"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_local_box_2
# Quitting the app mid-ticket: the runner died with it, so at the next boot the ticket goes
# back at once instead of sitting "in progress" for its 30-minute lease; a runner that is
# still alive keeps its job. The dead run's worktree is removed by the next run of that
# workstream -- never the user's own worktree, never one a live job holds.
run "a ticket the app quit on is queued again at the next start, and what is not built here says so"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_local_box_3
# R475-R477. An outbound request must not cost the macOS worker its life (the restart is
# pinned here on any platform; a real worker surviving is e2e_desktop_backend's step 5b, on
# a Mac only). A local workstream's Changes come from the folder, read-only. A run is the
# only check a Claude subscription token gets, so a run stamps it.
run "the desktop backend restarts itself fork-safe on macOS; local Changes come from the folder; a run checks the subscription token"  "$ROOT/infra/scripts/backend_tests.sh" \
  core.tests.test_desktop_fork_safety devtools.tests.test_stream_changes_local devtools.tests.test_run_vouches_for_token
# R478. Setup for a project on this computer: the app starts the box agent as its own child
# (`host_agent run --local`), which is given setup for its own projects and nothing a server
# box is given, and which leaves the folder byte for byte. The backend half is asserted on
# the profile it is booted with (here Postgres: this computer is never a server; the SQLite
# lane, test_gate `django-sqlite`, runs the routes as the app serves them).
run "setup runs for a project on this computer, and this computer is never a server (R478)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_local_setup devtools.tests.test_local_box_agent
run "the local box agent takes setup only, hands the project's credential to a named CLI, leaves the folder as it was and ends with the app (R478)"  "$PY" -m unittest \
  host_agent.tests.test_local
# R479, R480. Chat and ticket extraction on the project's Claude subscription: one module in
# the backend may reach the CLI driver, the CLI is offered the backend's reader tools and
# nothing of its own, and a key in the environment pays for nothing here.
run "chat and extraction run on the Claude subscription here; an ambient key pays for nothing (R479, R480)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_subscription_llm core.tests.test_harness_single_import
run "the chat CLI is offered only the backend's reader tools, a throwaway home and the token (R479, R480)"  "$PY" -m unittest \
  llm_core.harnesses.claude.tests.test_reader_tools_only llm_core.tests.test_transcript
# R484. The model's CLI is started with an exact allowlist BY NAME: the real routes, the real
# session and the real SDK transport, with a recorder for `claude` -- for a chat turn, a
# tool-free completion and a summary. The app's host token, the install secret, Django's
# settings and a key from the shell are absent, and the SDK's own `claude -v` probe (which is
# handed everything) is not run.
run "the model process never sees the app's own secrets (R484)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_subscription_llm_env
run "the CLI of an allowlisted credential is started with exactly its allowlist (R484)"  "$PY" -m unittest \
  llm_core.harnesses.claude.tests.test_childenv
# R482's server half: whether a subscription may be chosen is the server's answer, before a
# project exists and after.
run "the server says whether a project may spend a Claude subscription (R482)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_model_access_options
run "the box's changes question takes revs as revs and a path as a path"  "$PY" -m unittest host_agent.tests.test_executor
run "a run that died does not wedge its workstream"  "$PY" -m unittest runner.tests.test_stale_worktree_recovery
run "the desktop backend ends when the app that started it is gone"  "$PY" -m unittest runner.tests.test_tether
# R471 — a runner stopped mid-ticket used to leave the model CLI running in the user's folder.
run "stopping the runner stops everything it started"  "$PY" -m unittest runner.tests.test_proctree

# The ops namespace is staff-only and reads only: every tenant's data sits behind it.
run "the ops console is staff-only and writes nothing"  "$ROOT/infra/scripts/backend_tests.sh" opsconsole.tests.test_boundary

run "workstream tests (F16)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_streams_1 devtools.tests.test_streams_2
# A stream's work branch can change hands AFTER creation (R227): the user adopts the branch
# varic minted, or hands it back. Both planes, because the rule that matters is the one the
# CLAIM applies — a stream that flips mid-life must be withheld from a runner without the
# `user-branch` capability exactly as a created-user-owned one is, or that runner runs
# `git worktree add -B` on a branch someone has commits on.
run "a stream branch changes hands, cloud (R227)"  "$ROOT/infra/scripts/backend_tests.sh" devtools.tests.test_stream_adoption
# The Changes reader over real git: three-dot semantics, shipped vs empty, no compare_url on a
# branch that only exists on this disk, and a stale head when the branch moves under the client.
run "stream changes: real git"  "$PY" -m unittest llm_core.refscope.tests.test_changes
# GAP G2 / R67 (one-backend): "project delete cascade + monotonic ids" — the backend's own
# DeleteProjectTest x4 and the attachments case are in known_failures.txt; nothing asserts it.
# Three gates owed by the parity run: each item proposed a shard whose test: link pointed at a
# module preflight never ran, which would have let the registry call a real check "ungated".
run "the council answers (R124)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_consul devtools.tests.test_consul_vendor
run "workflow honest-status controlflow (R12)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_controlflow
run "PR review graph: the diff reaches the review, one review is posted"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_pr_review_graph
# GAP G3 / R157, R158, R333 (one-backend): "agent mode comes from the skill" and "declared output
# shapes are enforced" have no test on agentbuilder.exec_agent_shaped / rb_shapes.
# The shared engine cases (fan-in, repeat, query steps among them) on this backend's engine.
run "engine parity cases"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_engine_parity
# A database step runs on BOTH planes (R383, R129 v2 — 2026-09-18). The executor is one
# package, `services/integrations/database` (one file per engine behind a discovered
# registry), and each plane is a three-line adapter over it, so three layers are gated: the
# shared package (purity over the whole `integrations` package, the engine registry, a fake
# driver, the two nodes and every refusal by sentence, the catalog both planes serve), this
# plane's resolver over its own connection rows plus the run
# end to end (a saved row's host and its stored secret reach the driver seam; a missing,
# turned-off or unselected connection FAILS the run and never passes green), and the
# parity cases above, which hand both planes the same fake resolver. The REAL Postgres
# — a read-only session refusing a write, a commit a second connection sees, a refused
# password — is its own line below, beside the backend gate, because it boots a server.
run "database nodes, shared+pure (R383, R385)"  "$PY" -m unittest \
  integrations.tests.test_integrations_purity \
  integrations.tests.test_catalog \
  integrations.database.tests.test_registry \
  integrations.database.tests.test_live \
  integrations.database.tests.test_mysql \
  integrations.database.tests.test_nodes \
  integrations.mcp.tests.test_registry
run "database nodes run, never skip (R383, R129)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_database
run "an agent step can list the repo, cloud (R345)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_agent_tools_listing
run "an existing project gains the listing, cloud (R345)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_default_workflows_2 agentbuilder.tests.test_default_workflows_3
run "independent steps run at once, cloud (R174)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_workflow_parallel
# GAP R130, R161 (one-backend): "the trigger runs a review" / "agree -> refute -> summarise" —
# no backend test was found asserting either sentence.
# CLOUD counterparts of the two checks above. Preflight ran ZERO Django tests, so the workspace
# migration left agentbuilder.tests.test_api_workflow at 5 failures + 5 errors on main and nothing
# noticed. backend_tests.sh boots its own throwaway Postgres (or uses POSTGRES_* from CI) and is
# RED — never a silent skip — when it cannot get one.
# test_default_workflows / test_slack_oauth are in the gate too (backend_tests.sh takes many labels).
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
run "cloud workflow API + cancel + skills (Postgres)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_api_workflow agentbuilder.tests.test_api_workflow_coding \
  agentbuilder.tests.test_workflow_cancel agentbuilder.tests.test_default_skills \
  agentbuilder.tests.test_default_workflows \
  agentbuilder.tests.test_slack_oauth
# BOTH split modules on this line were over the ceiling. test_comment_fix.py (1,012 lines,
# 13 classes) became five topic siblings over a comment_fix_harness LEAF; test_cloud_degradation.py
# (522 lines, 9 classes) became three over a cloud_degradation_harness. Same trap as the preview
# gates above: this line named the MODULES, so a sibling missing from it silently stops being a
# preflight gate even though it still runs under test_gate.py. All eight are named; the censuses
# say 45 before / 45 after for comment_fix and 28 / 28 for cloud_degradation.
# THE ORIGIN→PROJECT BOUNDARY. Preflight ran none of these, so R220 was blessed against a
# suite nothing executed — and migration 0109 then changed the rule underneath it. A site
# origin decides which project a Build is filed against, so an ungated claim path is the one
# hole worth least: `test_origin_match` pins the wildcard rules and the per-workspace scoping,
# and the other four pin the routes that write and read them. Named as MODULES on purpose, the
# same trap the line below documents: a sibling missing here silently stops gating.
# THE SLACK LIFECYCLE, both halves of it. `tokens_revoked` used to DELETE the workspace's
# connections, so re-installing the app to grant new scopes produced a fresh row with no
# channel allowlist — and `_allowed_channels` denies by default, so every mention was dropped
# one step after being matched to the project, in silence (uat, 2026-09-13). Named as MODULES
# on purpose, the same trap the lines around this one document.
run "slack: a lost grant keeps its settings, one mention starts one run (R342, R343)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_slack_reconnect agentbuilder.tests.test_slack_webhook agentbuilder.tests.test_slack_mention \
  agentbuilder.tests.test_slack_mention_2 devtools.tests.test_slack_own_app
# A run that FAILS still tells the thread (R344). The predecessor guard covered one node on
# one lane — `fix` — while the same hole sat open on the debug lane and produced $1.10 of
# spend, a green step and total silence (uat, 2026-09-14). Named as a MODULE, like the line
# above it: this one is the whole-graph invariant, so a lane added later is covered without
# anyone remembering to extend it.
run "slack: a failed run still tells the thread (R344)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_slack_never_silent agentbuilder.tests.test_slack_debug_lane \
  agentbuilder.tests.test_debug_seed
# THE ANSWER A THREAD READS, and where the technical half goes when somebody asks for it
# (R341, R346). The reveal was ephemeral by design — pressing the button got
# "only visible to you" — so it posts into the thread now, at most once, with the
# `response_url` kept as the fallback for a post that cannot happen. Named here because both
# shards' `test:` links point at these two suites and NOTHING was running them: a shard whose
# test no gate executes is blessed-but-ungated the moment a human signs it.
run "slack: the answer is plain and the detail reaches the thread (R341, R346)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_slack_answers agentbuilder.tests.test_slack_details_click
run "a site origin is a workspace boundary (R220, R247)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_origin_match devtools.tests.test_extension_origins devtools.tests.test_extension_projects \
  devtools.tests.test_extension_private_origins devtools.tests.test_extension_site
run "cloud PR review degrades honestly (R91)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_cloud_degradation_action agentbuilder.tests.test_cloud_degradation_gate \
  agentbuilder.tests.test_cloud_degradation_read \
  agentbuilder.tests.test_comment_fix_classify agentbuilder.tests.test_comment_fix_fanout \
  agentbuilder.tests.test_comment_fix_fetch agentbuilder.tests.test_comment_fix_flow \
  agentbuilder.tests.test_comment_fix_wiring \
  agentbuilder.tests.test_builder_review agentbuilder.tests.test_review
run "workflow agent model resolves honestly, cloud (R95)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_agent_model_resolution
# Harness models are resolved PER VENDOR instead of shipping stored columns raw (R127).
# Migration 0086 exists because placeholder Claude ids were live behaviour.
run "cloud resolves models per vendor (R127)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_harness_resolution_1
run "workflow agent model is required to SAVE, never to RUN, cloud (R97)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_agent_model_required
run "GitHub identity + real errors, cloud (R92)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_github_identity agentbuilder.tests.test_review_identity
# Key rotation must reach EVERY table holding Fernet material (R292). It covered two of
# the five encrypted columns in the tree, and every remaining one FAILS CLOSED on an
# undecryptable blob — Connection.secret_config, extra_provider_keys and app_env all
# degrade to {} rather than raising. Since Step 6b the connection column holds BOTH
# credentials, so the one it used to skip is now the one that matters most. That posture is correct (a dead key must not 500 the
# claim gate) and it is precisely why a column this command skips is invisible: after step
# 4 of the rotation procedure drops the old key, such a row reads as a credential the user
# never configured. The suite runs the real procedure — write under OLD, rotate under
# [NEW, OLD], then DROP OLD and read — because rotating and reading while the old key is
# still configured would pass whether or not the command touched the row.
# Step 4's exit gate (R291): nothing outside `devtools.credresolve` reads a credential off a
# model. Two careful surveys of this codebase disagreed by ELEVEN readers — the second found
# `api/__init__._resolve_anthropic_key` fanning out to chat, preview, extract, streams and
# consul, none of which any chain consulted. A third survey would not have settled it either;
# this makes the count checkable instead of surveyable. Its allowlist is a RATCHET that may
# only shrink, and Step 6b shrank it to EMPTY: the model that declared the columns is gone
# and both writers now reach the request fields through a table. An empty ratchet is the end
# state, not a disabled one — the suite fails on an entry that is not needed.
# Editing a connection must not erase the state kept beside it (R293). `update_connection`
# merged `secret_config` and REPLACED `public_config` — correct while that field held only
# `{repo}` and the editor round-tripped every key it knew. It now carries adoption
# provenance, the conflict record, `was_effective` and the validation stamps, none of which
# any editor sends back. Dropping `conflict_winner_id` does not raise: it silently returns
# preference to creation order and lets the credential the user was told had LOST act again.
# Both planes, because the two update paths are deliberate mirrors.
run "an edit keeps a connection's provenance, cloud (R293)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_conn_public_config
# The two things a credential SURFACE has to be able to do (R293), on both planes. Neither is
# served by anything that already exists, and each owns a property no feature test can see.
#   VALIDATION IS PER ROW. `POST /credentials/revalidate/` validates whatever the resolver
#   picked, which on a conflicted project is the WINNER — the record the user already believes
#   works. R293 promises the surface can say which token the vendor actually accepts, and that
#   needs the LOSER asked too. This endpoint is also what drains the `unchecked` state:
#   `_validation_state` reads an UNSTAMPED connection as VALID, deliberately, because until now
#   no connection writer validated anything at all. On local it is additionally the proof that
#   the stamp went through `set_public_config` and not the editor's path — `update_connection`
#   merges the stored reserved keys back over the incoming ones, so a validate routed through
#   it would have the STALE `validated_at` win and record nothing, silently.
#   RESOLUTION LOSES `was_effective` UNLESS IT IS COPIED FIRST. R293: "the record of what was
#   effective before the change survives on the connection" — and adoption writes it on the
#   LOSING row, so choosing the other one destroys it at the exact moment it is needed.
#   Verified by mutation on both planes: dropping the copy turns the named test red and
#   nothing else, which is why it is named rather than implied.
#   `acts` IS PINNED AGAINST THE RESOLVER, in `WhichRowActs` on both planes: the field must
#   name the row the runner actually bills to, and a listing that read preference off its own
#   order would decide that by what the row is CALLED. Mutation-verified two ways — tie-break
#   the group newest-first, or drop `acting_row_id`'s internal sort and list by name — and
#   both turn `test_the_oldest_row_acts_not_the_alphabetically_first` red on both planes.
run "validate and resolve one connection, cloud (R293)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_conn_actions
# TURNING A CONNECTION OFF (R317/R318). `enabled` is a SECOND AXIS, not another value of the
# state vocabulary, and the promise lives at the RESOLVER rather than at the button: if the
# only thing stopping a run from spending a turned-off connection were that the UI does not
# offer it, every non-UI caller — the webhook path, the runner credential endpoint, a step
# naming a connection id — would go on spending it and nothing would fail visibly. The shared
# half is in `credentials_core.tests.test_resolve` below (it drops a disabled view above EVERY rung,
# so an explicitly named disabled connection refuses rather than falling through to a
# different credential). Named here is the half that needs a plane: the dedicated route, the
# proof that a form save cannot turn a connection back on, and the v31 -> v32 column probe —
# guarded, because an unguarded ALTER raises inside the migration's try and the recovery
# clause drops every run-state table, this user's connections and their secrets among them.
run "turning a connection off, cloud (R317/R318)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_conn_enabled
# GAP R314 (one-backend): "a recheck moves the served state out of the warning" — on a local
# subscription Check now is gone by design (R474, R477); the hosted sentence is unasserted.
# Explicit revocation (R292's "clearing a credential clears it everywhere"). Until `clear`
# landed, NO endpoint could remove a credential: every writer is guarded on non-blank so a
# blank means "leave alone", which is right — the UI cannot echo a secret back, so a blank
# field is the normal state of a form nobody is editing.
# A CLEAR THAT DOES ONE HALF IS WORSE THAN NO CLEAR, and that is what these two suites are
# for. Each plane has TWO records: the legacy secret (`ProjectCredential`'s column /
# `Store.github_token`), which the resolver still offers as a rung, and the connection row
# adoption made from it. Null the legacy half and skip the mirror -> the ROW keeps serving the
# token. Run the mirror and leave the legacy half -> adoption declines to revoke and the LEGACY
# rung keeps serving it. Both look like a successful revocation on screen and neither is one,
# so both suites assert the RESOLVER rather than the tables. Mutation-verified in both
# directions on both planes: each half removed, the resolver still hands back the token the
# user was told they had deleted, and the suite goes red on exactly that.
run "clearing a credential revokes it everywhere, cloud (R292)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_cred_clear
# An inbound GitHub event resolves to the projects that own that repo and no others.
# `github_webhook` defaults a missing `repository.full_name` to '', and the matcher compared
# by equality against that default — so a payload with no repository block matched every
# project with a blank `github_repo` AND every github connection with no `repo` key, and
# fired their active workflows. The credential consolidation is what made that broad rather
# than obscure: `Project.github_repo` now owns the repo and adoption never copies it, so a
# BLANK CONNECTION MIRROR IS THE NORMAL CASE. Second hole in the same function: its own
# comment claims a deleted project never matches, but only the Project query filtered
# `deleted_at` — a Connection outlives its project's soft delete and re-admitted it.
run "a webhook fires only the repo's own projects (R291)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_webhook_repo_match
run "only the seam reads a credential (R291)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_no_direct_credential_reads
run "key rotation reaches every encrypted column (R292)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_credential_rotation
# One credential, one record (R291). Four resolution chains produce THREE different winners
# for the same two tables today, and the two secrets are inverted against each other: GitHub
# prefers the connection where it looks at one at all, Anthropic prefers the Settings column.
# `credentials_core` is the single order both planes now ask; these three steps are its pure
# half and its two providers, and all three are named because each covers what the others
# cannot. The pure suite owns the PRECEDENCE (a store made of dicts — no DB, no Fernet, no
# keychain), and the providers own what a fake store can never prove: that the rows and
# columns really are where they are said to be.
#
# Both providers offer the same three rungs — rows, a TRANSITIONAL legacy identity, the
# shared varic-bot — and the sharp edges each one gates, which prose could not:
#   both — the legacy identity is the project's OWN and has no connection row, exactly like
#   the bot token. `ConnectionView.shared` is the only thing telling them apart; conflate
#   them and a project that never chose varic-bot posts as it, under a public name,
#   discovered by reading the PR. The bot's refusal when unprovisioned is gated TWICE on
#   local, at the view and at the secret, because the first guard makes the second
#   unreachable-and-therefore-invisible until someone lists the bot unconditionally.
#   local — a Claude SUBSCRIPTION token must NEVER come out of `connections.secret_config`,
#   which is plaintext JSON on the user's disk by its own DDL comment. The row is the record;
#   the bytes stay sealed in the OS keychain and arrive via VARIC_ORCH_OAUTH_TOKENS. A wrong
#   implementation reads the row and passes every functional test, so the suite writes a
#   decoy there for it to find. Both legacy rungs sit BELOW the rows, so Step 3's backfill
#   actually changes which identity is reported rather than silently changing nothing.
#   `test_conflict` is here rather than beside the endpoints because it holds the same kind of
#   thing: the GROUP-level questions — which two rows a conflict is between, what the survivor
#   keeps, and which row ACTS — each of which a plane that answered for itself would turn into
#   a second precedence. `acting_row_id` is the newest of the three and the one with a live
#   history: the wire row could not say which credential acts, so the UI reimplemented
#   `preference_key` in TypeScript. `ConnectionRow.acts` is served instead, off this function,
#   and the id-order-is-creation-order rule lives HERE so a caller's `ORDER BY name` cannot
#   change the answer — the alphabetical bug already paid for once in `credresolve/store.py`.
#   Pure dicts, no DB, no plane.
run "one credential order, shared+pure (R291)"  "$PY" -m unittest \
  credentials_core.tests.test_resolve \
  credentials_core.tests.test_registry_contract \
  credentials_core.tests.test_conflict \
  credentials_core.tests.test_credentials_core_purity
# The VENDOR half of the same package: what actually produces the stamps `provenance.py`
# names. Its own line because nothing else runs it — every CALLER's suite patches the
# validators out, so the rewrite from `requests` onto `httpx` shipped untested, and the two
# halves that rewrite changed are both invisible from a caller: the classic-PAT scope check,
# and `follow_redirects=True` (httpx does NOT follow where requests did, so a RENAMED repo
# answering 301 stamps a working token as broken and the claim gate refuses runs on it).
# Hermetic — httpx is driven through a MockTransport; no network, no plane, no DB.
run "credential vendor checks, shared+pure (R291)"  "$PY" -m unittest credentials_core.tests.test_validate
run "credential store, cloud: legacy is not the bot (R291)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_credresolve
# The backfill that moves the secrets (R292) and the one case it may not decide on its own
# (R293). Two properties carry this step and neither is visible in a passing feature test.
#   R293 — a project holding two DIFFERENT tokens has been half-working: one drove workflows,
#   the other drove coding runs. The user pasted both months ago and has no copy, so a
#   backfill that overwrote one performs an unrecoverable deletion with nobody watching. The
#   suite fails the moment adoption keeps one row instead of two, and pins the pre-change
#   effective source on the row, because "which key was billing last week?" has to stay
#   answerable after the winners change.
#   R292 — the repo is NOT copied. `Project.github_repo` is the single source of truth, and a
#   duplicate is how the live wrong-repo bug happened; a copy made once at migration time would bake it into every migrated project.
#   The gate is the declared key set, not a list of fields to remember not to copy.
# ADOPTION IS GONE (Step 6b): with the legacy columns dropped there is nothing to move, so the
# backfill, its command and its fixture matrix went with them. What replaced them is the claim
# that a writer must still make and that no functional test notices — the row a save lands on
# is the row `credresolve` will RESOLVE. A writer that mints its own row while the resolver
# prefers another reports a successful save and changes nothing the user can see, which is the
# defect this phase exists to delete, reintroduced from the write side.
run "a saved credential is the one that resolves (R291/R293)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_credwrite
# GAP R177 (one-backend): "a stale mirror does not win" is not asserted by name below.
run "the project owns its repo, the connection mirrors it (R177)"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_github_scope agentbuilder.tests.test_github_link_repo
# Connect GitHub from the desktop app's cloud view: consent happens in the SYSTEM browser, which
# is often signed in to nothing. An anonymous desktop arrival is sent through the hosted sign-in
# and the same callback resumed — with the exact-user guard still deciding, and GitHub's
# single-use code never spent before it passes. The callback and chain suites ride along because
# they pin the same exits (a bare `/open`, a desktop failure read on `/github/return`).
run "Connect GitHub survives a signed-out system browser"  "$ROOT/infra/scripts/backend_tests.sh" \
  agentbuilder.tests.test_github_oauth_resume agentbuilder.tests.test_github_oauth_callback \
  agentbuilder.tests.test_github_oauth_chain
# Step 4: every READER asks that one order (R291). A separate gate from the resolver's,
# because the bug does not live in the resolver — it lives in twenty-nine call
# sites, eleven of which consulted no chain at all and simply read a column. The suite is
# built around the two projects the old readers could not serve:
#   a CONNECTION-ONLY project — no `ProjectCredential` row at all — which could not run a
#   cloud coding job (the runner endpoint 404'd on the missing ROW, and that row survives
#   this phase, so a row-shaped check would have become a 200 full of nulls instead), could
#   not clone, could not list branches, and looked Anthropic-less to the model picker while
#   a workflow LLM node billed happily to the same key.
#   a project holding BOTH secrets, DIFFERENTLY — where every reader must now name the same
#   winner. A suite that only asserted "a token comes back" passes on four different tokens,
#   which is exactly the state this step ends.
# R92 is re-asserted here in BOTH directions rather than assumed: 'bot' without a provisioned
# bot refuses on the builder path too now (it used to borrow the project's own connection),
# and 'account' never borrows the bot. A breach publishes under a real person's name.
run "every credential reader asks one resolver (R291)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_credreaders
# Ticket identity is the load-bearing half of the verticals removal: ids are minted from an
# atomic per-lane counter, and "dense + unique under CONCURRENT extraction" is the property
# that the old read-then-max scheme silently failed. Density is asserted separately from
# uniqueness on purpose — a retry-only fix passes uniqueness and drops allocations. Both
# homes are gated because the two engines heal differently: Postgres heals on retry (sibling
# savepoint keeps the counter bump), SQLite cannot (ROLLBACK takes it), so SQLite walks past
# occupied ids inside the write lock instead. R112 + R111 (no ticket invisible on its board).
run "ticket ids dense+unique under concurrency, cloud (R112)" "$ROOT/infra/scripts/backend_tests.sh" devtools.tests.test_tickets_1.TicketIdAllocatorTest
# GAP G4 / R111 (one-backend): the board status mapping ("claimed but not started reads as
# queued") has no backend test; ticket ids are the row above.
run "a blocked ticket says why, cloud (R147)"  "$ROOT/infra/scripts/backend_tests.sh" devtools.tests.test_blocked_reason
# A box workspace's queued ticket runs on that project's box and only there (R428); a box that
# dies mid-ticket re-queues it once, and a second loss blocks it with a sentence (R430).
run "a box ticket runs on its own box (R428)"  "$ROOT/infra/scripts/backend_tests.sh" devtools.tests.test_host_demand
run "a lost box re-queues once, then blocks (R430)"  "$ROOT/infra/scripts/backend_tests.sh" devtools.tests.test_box_loss
# A workspace's first healthy box check-in moves its projects off the shared fleet: the fleet
# row stands down, the old runner token stops working, another workspace is untouched, and the
# ops console lists the box and its queue without ever showing its token (R432).
run "a healthy box takes its workspace off the fleet (R432)"  "$ROOT/infra/scripts/backend_tests.sh" devtools.tests.test_box_cutover
run "the ops console lists boxes and their queue, staff only (R432)"  "$ROOT/infra/scripts/backend_tests.sh" opsconsole.tests.test_boxes
# The app's own .env.local must reach a LOCAL run: a fresh worktree carries TRACKED files only,
# so the product told the user to create a file no run could ever read. The gate is as much
# about the ALLOWLIST as the copy — "copy what's ignored" would drag node_modules into every
# worktree, and a copied secret must still be uncommittable. R148.
# WAS one 578-line runner.test_env_materialisation; it is now three topic modules. This step
# NAMES them rather than discovering them, so every sibling has to be listed here or the ones
# left out stop being gated while the step stays green — a gate that names a file does not fail
# when the code moves, it quietly stops checking. Still 30 tests.
run "the app's env reaches a local run (R148)" "$PY" -m unittest \
  runner.tests.test_env_materialisation_local runner.tests.test_env_materialisation_subworktree \
  runner.tests.test_env_materialisation_claim
# The pipeline BUILT code and REVIEWED it and never RAN it — the deterministic gate fired only
# for preview-seeded tickets, so an ordinary ticket was written, read by LLM passes and shipped.
# It runs on every ticket now, and the half that decides whether the gate SURVIVES is the blame
# rule: a repo already red would fail every ticket forever and the gate would be switched off.
run "a build failure is blamed only when the build worked before"  "$PY" -m unittest runner.tests.test_build_gate_baseline
# PURE PYTHON — needs no node. It had landed inside the `if command -v node` block beside
# the frontend npm run, so on a host without node BOTH halves of the parity pin vanished
# and preflight still passed. A gate that disappears with its sibling is not a gate.
# (PR #451 review 4)
run "fence protocol: the two parsers agree (shared corpus)"  "$PY" -m unittest plans_core.tests.test_fence_parity \
  plans_core.tests.test_review_fence
# The gate's OWN classification — pass / fail / each honest skip reason — lives here, and
# this suite (22 cases) was run by NOTHING: not preflight, not CI. So while the branch
# claimed "the build actually runs", no gate anywhere executed the code that decides what a
# build outcome IS. Found by the PR #451 review 3.
# A stale worktree dir must be recognised as debris even when a LIVE worktree path has it as a
# prefix — the 2026-08-16 "already exists" wedge, still live until 2026-08-17.
run "orphaned worktree cleanup is an exact match"  "$PY" -m unittest runner.tests.test_worktree_cleanup
run "lessons core (shared, pure)"        "$PY" -m unittest lessons_core.tests.test_lessons_core
# The product-intent KB block is rendered by ONE function for two stacks (§2.4). Gating the
# pure half here is what keeps the desktop's injected block byte-identical to the cloud's —
# a second renderer is the drift this shared module exists to make impossible. The local
# adapter's own gate (caps, blessed-only, the three injection surfaces, v22→v23) rides below.
# The KB's ONLY protection against becoming the verticals it replaced is that the caps are
# code-enforced and the truncation is VISIBLE — prose cannot enforce either, so the pure
# module is a gate: 30-entry cap, 4800-char budget truncating at an ENTRY boundary with a
# visible marker, empty KB rendering nothing. Shared by the Django adapter and the local
# SQLite twin (the lessons_core pattern) so two adapters cannot compute one budget two ways. R113.
run "knowledge core (shared, pure)"      "$PY" -m unittest knowledge_core.tests.test_knowledge_core
run "knowledge (caps + injection, R113)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_knowledge_crud devtools.tests.test_knowledge_render \
  devtools.tests.test_knowledge_prompt devtools.tests.test_knowledge_claim
# The cloud adapter's suite WAS one 1,952-line devtools.test_lessons; it is now nine topic
# modules. This step names its modules rather than discovering them, so every module has to be
# listed here or the ones left out stop being gated while the step stays green — a gate that
# names a file does not fail when the code moves, it quietly stops checking. Still 105 tests.
run "lessons cloud adapter (Postgres)"   "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_lessons_upsert devtools.tests.test_lessons_reinforce devtools.tests.test_lessons_recall \
  devtools.tests.test_lessons_api_get devtools.tests.test_lessons_api_post devtools.tests.test_lessons_grounding \
  devtools.tests.test_lessons_provenance devtools.tests.test_lessons_shadow devtools.tests.test_lessons_reset
# The RUNNER side of the same feature was one 667-line runner.test_lessons; it is now four
# topic modules over a leaf harness. Named, not discovered, for the reason above — and the
# rule this step is titled after (an OpenAI worker is never distilled by an Anthropic model)
# lives in the _distill sibling, so dropping any of the other three would leave the title
# true and the suite half-gated. Still 64 tests.
run "lesson distill respects provider"   "$PY" -m unittest \
  runner.tests.test_lessons_fetch runner.tests.test_lessons_distill \
  runner.tests.test_lessons_prompt runner.tests.test_lessons_hints
# test_preview.py was 5,722 lines; its 37 classes now live in topic siblings. This gate ran
# the MODULE by name, so every sibling has to be named here or its tests silently stop being
# a preflight gate (test_gate.py discovers them either way, but preflight is what blesses).
# 2026-08-22: the last 776 of those lines split again. `test_preview` now holds only
# `PreviewWebTest` — the fixture ~20 suites subclass — and `PreviewBootResilienceTest` (556
# lines on its own) is partitioned by topic across the two `test_preview_resilience_*`
# siblings. R47 links into the install one, so both are named here.
# test_preview_grounding.py was 1,310 lines; its 9 classes now live in topic siblings over a
# shared preview_grounding_harness. Same trap as the R13 gate above: this line named the MODULE,
# so a sibling missing from it silently stops being a preflight gate even though it still runs
# under test_gate.py. All six are named; the census says 96 tests before and 96 after.
# test_snapshot_edit.py was 659 lines; its 10 classes now live in three topic siblings. Same
# trap as the grounding gate above: this line named the MODULE, so a sibling missing from it
# silently stops being a preflight gate even though it still runs under test_gate.py. All
# three are named; the census says 74 tests before and 74 after.
# BOTH sides of this gate were split. test_route_enum.py (1,120 lines, 22 classes) became six
# topic siblings over a route_enum_harness LEAF; test_preview_neverinvent.py (1,080 lines, 7
# classes) became five over a preview_neverinvent_harness. Same trap as the R13 gate above: this
# line named the MODULES, so a sibling missing from it silently stops being a preflight gate
# even though it still runs under test_gate.py. All eleven are named; the censuses say 70 before
# / 70 after for route_enum and 68 / 68 for neverinvent.
# test_preview_worktree.py was 1,450 lines; its 5 classes now live in topic siblings over a
# shared preview_worktree_harness. Same trap as the R13 gate above: this line named the MODULE,
# so a sibling missing from it silently stops being a preflight gate even though it still runs
# under test_gate.py. All seven are named; the census says 65 tests before and 65 after.
# test_preview_scan_path.py was 985 lines; its 7 classes now live in four topic siblings over a
# shared preview_scan_path_harness. Same trap as the R13 gate above: this line named the MODULE,
# so a sibling missing from it silently stops being a preflight gate even though it still runs
# under test_gate.py. All four are named; the census says 69 tests before and 69 after.
# The only gate that will ever run this: the rulebook records that there is no Python CI job.
# test_preview_decides.py was 648 lines; its 8 classes now live in four topic siblings over a
# shared preview_decides_harness (a LEAF, not itself a test module). This line named the MODULE,
# so every sibling has to be named here or its tests silently stop being a preflight gate. R74
# links into the router one; the census says 31 tests before and 31 after.
run "the chat EDIT tool (sandbox + opt-in)"  "$PY" -m unittest llm_core.tools.tests.test_edit_tool
# FB-24: chat must never run on a model it did not name. Two halves of one defect —
# /harnesses/ names the resolved project default, and the pre-stream guard validates THAT
# rather than chat's own haiku constant. Without the second half a google-pinned project's
# refusal fired inside the generator: a broken frame mid-stream, a 502 on the one-shot route.
run "chat names the model it runs, and refuses a dialect nothing serves (R108, R142)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_plane_parity devtools.tests.test_endpoint_unlisted devtools.tests.test_provider_gate_cloud \
  devtools.tests.test_provider_pin
# The read tools' sandbox was never gated, and neither was the grep filter that told the model
# code did not exist — the tool the agent leans on hardest for every real edit turn.
run "the chat READ tools (sandbox + grep filter)"  "$PY" -m unittest llm_core.tools.tests.test_tool_sandbox
# R138. On a project on this computer a reply the person stopped watching is still finished and
# saved: the real stream route, closed mid-turn, on the subscription and on an API key; a quiet
# turn says it is alive; a hosted turn still ends with its request.
run "a chat turn on this computer outlives whoever was watching it (R138)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_chat_turn_outlives
run "a chat turn has a ceiling"  "$PY" -m unittest llm_core.tests.test_chat_ceiling
# GAP R139 (one-backend): "plan mode pins allow_edits false" has no backend test; tail-append and
# Build provenance are in the plans row below.
# R145, R150. A chat Review reads the workstream's real changes -- the folder on this computer,
# GitHub's compare on a cloud project: what the Changes pane shows -- or is refused before
# anything is written; a model that cannot call tools is handed the diff as text; and "Draft fix
# tickets" drafts the review's findings. The real stream route on a real git folder.
run "a chat Review reads the real diff or refuses (R145, R150)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_chat_review_route devtools.tests.test_chat_review_paths \
  devtools.tests.test_chat_review_refusal devtools.tests.test_chat_review_injected \
  devtools.tests.test_chat_review_cloud devtools.tests.test_chat_review_tickets
# The cloud twin of the split above: devtools.test_chat_modes was 1,508 lines and is now seven
# topic siblings. This step named the MODULE, so every sibling has to be listed here or the ones
# left out stop being gated while the step stays green — a gate that names a file does not fail
# when the code moves, it quietly stops checking. `harness_chat_modes` holds the shared fixtures
# and carries no tests, so it is deliberately NOT named: Django would collect nothing from it.
# Still 82 tests.
run "cloud plans: one shared document, stale-revision 409 (R144)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_chat_modes_turn devtools.tests.test_chat_modes_pane devtools.tests.test_chat_modes_artifact \
  devtools.tests.test_chat_modes_build devtools.tests.test_chat_modes_lanes devtools.tests.test_chat_modes_twin \
  devtools.tests.test_chat_modes_validate
# GAP G6 / R149, R265 (one-backend, owner): a workstream's chat reading its own branch — on this
# computer chat reads the folder as it is (R461).
# FB-1: the file tree and the rulebook scan prompt are the other two places a repo's real
# config either reaches the model or silently does not. Ungated until now — which is how a
# shipped rulebook came to say the ESLint config and CI YAML "were not accessible".
run "the file tree sees the repo (R107)"  "$PY" -m unittest llm_core.prompts.tests.test_prompts
# Same requirement: the shared copy and the backend's fallback tree must hide the same paths.
run "deny-set twins agree (R107)"  "$PY" -m unittest llm_core.tools.tests.test_deny_set_twins
# FB-33 / R135: the tool told the model "not found in the codebase" after a 2s, unscopeable,
# single-extension walk, and chat repeated it to the user about a string in their own repo.
# Covers the three outcome messages, `path` scoping + its escape refusal, the repo-root-only
# build/dist prune, the tool-call log lines, and the local↔cloud normalisation parity that
# nothing compared for months.
# test_grep_honesty.py was 1,790 lines; its 20 classes now live in topic siblings, and
# every one has to be named here or it silently stops being a preflight gate.
run "a bounded search reports a bounded result (R135)"  "$PY" -m unittest \
  llm_core.tools.tests.test_grep_honesty \
  llm_core.tools.tests.test_grep_honesty_scope \
  llm_core.tools.tests.test_grep_honesty_budget \
  llm_core.tools.tests.test_grep_honesty_parity \
  llm_core.tools.tests.test_grep_honesty_prompt \
  llm_core.tools.tests.test_grep_honesty_rg
# One client, a verdict vocabulary that grows on the server — the same shape as the API-parity
# check above. A verdict the panel does not know degrades to the catch-all "the check didn't come
# back … what's above is a prediction", about a change that may never have been made.
# BOTH modules on this line have now been split, in two PRs that crossed. This enumeration is
# the UNION of the two.
# test_preview_edit.py was 792 lines; its 9 classes now live in four topic siblings over a
# shared preview_edit_harness (a LEAF, not itself a test module). Same trap the ports and
# recipe comments below record: this line named the MODULE, so a sibling missing from it
# silently stops being a preflight gate even though it still runs under test_gate.py. All
# four are named; the census says 58 tests before and 58 after. R59 and R73 gate on
# test_preview_edit_commit.
# test_preview_mirror.py was 701 lines; its 8 classes now live in three topic siblings over a
# shared preview_mirror_harness, for the same reason and with the same trap. R58 links into
# the RAM one; the census says 42 tests before and 42 after.
# test_determinism.py was 544 lines; its 10 classes now live in three topic siblings over a
# shared determinism_harness (a LEAF, not itself a test module). Every sibling must be named
# for the same reason as the R38 line above; the census says 61 tests before and 61 after.
# test_preview_ports.py was 872 lines; its 7 classes now live in four topic siblings over a
# shared preview_ports_harness. Same trap: this line named the MODULE, so a sibling missing
# from it silently stops being a preflight gate even though it still runs under test_gate.py.
# All four are named; the census says 46 tests before and 46 after.
# test_recipe.py was 1,020 lines; its 10 classes now live in five topic siblings over a
# shared recipe_harness. This gate named the MODULE, so a sibling missing from it silently
# stops being a preflight gate — the same trap the ports and streams comments above record.
# All five are named; the census says 64 tests before and 64 after. The harness carries the
# repo fixtures and no tests of its own, so it is not named: there is nothing to run.
run "llm transparency log (R34)"  "$PY" -m unittest llm_core.harnesses.claude.tests.test_llm_log
run "app-env control-var parity (LOW-1)"  "$ROOT/infra/scripts/backend_tests.sh" devtools.tests.test_app_env
# GAP R102 (one-backend): "create fires the rulebook scan" is walked only by
# infra/scripts/e2e_desktop_scan.py, which is not a gate row and not a linkable test.
run "web API: projects and tickets"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_projects_1 devtools.tests.test_projects_2
run "runner ship/merge tests (F10/F17)"  "$PY" -m unittest runner.tests.test_streams_merge
run "runner branch/PR naming (R24)"      "$PY" -m unittest runner.tests.test_branch_naming
# How varic names what IT mints (R223/R224/R225), and what changes when a project states
# its own template. The backend's copy and the runner's originals are hand-kept twins; this
# is what keeps a PR title agreeing with the branch it is opened from.
run "minted branch naming twins (R223)"  "$PY" -m unittest \
  runner.tests.test_branch_naming_twins \
  runner.tests.test_branch_naming_templates \
  runner.tests.test_branch_naming_pr_titles
run "branch and PR-title templates are a project setting, previewed before they are saved (R224, R226)"  "$ROOT/infra/scripts/backend_tests.sh" \
  devtools.tests.test_naming_settings
run "runner harness config (R40)"        "$PY" -m unittest runner.tests.test_harness_config
run "effort reaches the model flag (R104)" "$PY" -m unittest runner.tests.test_effort_threading
# A posted PR review must never anchor a comment to code it did not read (R152). Pure
# diff arithmetic over REAL git repos — no network, no gh, runs in ~2s.
run "PR-review line mapping (R152)"      "$PY" "$ROOT/infra/scripts/tests/test_pr_review_post.py"
# Multi-runtime seam (QM_ADOPTION_PLAN). These existed and NOTHING ran them — the
# epic's whole "done" rested on suites CI never executed. Run as ONE batch on
# purpose: split into separate processes they hid a real defect where the two
# import spellings produced two adapter registries.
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
# R0 as a test with a name, so the shard can link it: project -> ticket -> done with the real
# runner started as the app starts it (base-branch mode), one branch left, the default branch
# and the folder's checkout untouched, no remote. G7 / R1 (a non-`main` default branch) waits
# on the product fix; nothing asserts it.
run "real-stack classic e2e (R0 classic run)"  "$PY" -m unittest \
  infra.scripts.journeys.test_e2e_desktop_classic
# The same journey on every AI that is not Claude (ANY_MODEL_PLAN slice 10, R596): ChatGPT on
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
# R4, R5, R6 on the same stack: a workstream started from a chat gets its minted branch and a
# seeded conversation; a ticket made from a workstream's chat runs on the WORKSTREAM's branch
# and leaves no per-job branch; Ship moves the default branch to the workstream's tip.
run "real-stack STREAM e2e (Journeys 4/5/6: promote, run, ship)"  "$PY" -m unittest \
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
# THE FENCE PROTOCOL IS IMPLEMENTED TWICE — plans_core (server) and ChatTab/helpers.ts
# (client) — and both read the SAME assistant bytes, so a disagreement means the two ends
# believe different things about one message. That produced two user-visible bugs (the ghost
# card, and raw fence JSON in the transcript), and neither side's own suite could see them.
# ONE corpus, asserted by BOTH: services/plans_core/fence_corpus.json. The npm run above
# covers the TS half; this is the Python half.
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
