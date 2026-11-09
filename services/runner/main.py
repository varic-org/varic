import argparse
import concurrent.futures
import dataclasses
import fcntl
import fnmatch
import glob
import hashlib
import importlib
import inspect
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
from collections import defaultdict

import requests


# The runtime seam (Slice 1, docs/private/QM_SLICE_1_RUNTIME_SEAM.md): every CLI spawn below
# goes through a runtime's .run(). WHICH runtime is resolved from the model via the
# catalog's `dialect` (D10: one model → one runtime, routing policy lives in DATA).
# Dual-context import — the runner is loaded both as a package (runner.main) and
# flat (import main from runner/). Importing an adapter REGISTERS it.
def _seam_module(name):
    """Import a sibling runner module with ONE identity, whichever way main was
    loaded (`import main` flat, or `from runner import main`).

    Without this the two spellings produce two copies of every adapter and
    therefore TWO runtime registries — an adapter can register into the one this
    module never reads, surfacing as "runtime not available" for something
    demonstrably imported. Reusing an already-loaded copy is what makes the order
    of imports irrelevant; aliasing only afterwards is not enough."""
    mod = sys.modules.get(f'runner.{name}') or sys.modules.get(name)
    if mod is None:
        try:
            mod = (
                importlib.import_module(f'.{name}', __package__)
                if __package__
                else importlib.import_module(name)
            )
        except ImportError:
            mod = importlib.import_module(name)
    sys.modules.setdefault(name, mod)
    sys.modules.setdefault(f'runner.{name}', mod)
    return mod


# main.py is loaded both ways too — as `runner.main`, as a flat `import main` by a
# couple of scripts and tests, and as `__main__` when run as a script. Register every
# spelling for THIS module up front so a sibling below binds the one live `main` object
# instead of importing a second copy with its own module state. Same argument as
# _seam_module above.
sys.modules.setdefault('main', sys.modules[__name__])
sys.modules.setdefault('runner.main', sys.modules[__name__])


_runtime_seam = _seam_module('runtime')
_rt_claude = _seam_module('runtime.claude')  # importing an adapter REGISTERS it
_rt_codex = _seam_module('runtime.codex')
_rt_pi = _seam_module('runtime.pi')
_degenerate = _seam_module('runtime.degenerate')
_nochange = _seam_module('nochange')
_catalog = _seam_module('model_catalog_gen')


def _runner_env(suffix: str, default=None):
    """Read a VARIC_<suffix> runner env var."""
    return os.environ.get(f'VARIC_{suffix}', default)


# ─── Per-thread stdout capture (so each ticket's transcript can be stored) ────
#
# The python orchestrator runs each chain in its own thread and only print()s
# worker output to the journal — nothing reached complete_job, so job logs were
# 0 bytes. This installs a thread-safe tee over sys.stdout: every write still
# goes to the real stdout (journal unchanged), and if the *current* thread has
# registered a capture buffer the text is also appended to it. Each chain thread
# registers one buffer and snapshots/resets it per ticket, so parallel chains and
# sequential tickets never see each other's output.
#
# SAFETY: this runs in prod under systemd. The capture path must NEVER raise into
# the orchestration flow — on any error we still write to real stdout and keep
# going. A single ticket's captured log is capped (last ~4 MB) to avoid runaway
# growth; gzip downstream handles the rest.

_TEE_LOG_CAP = 4 * 1024 * 1024  # keep at most the last ~4 MB of one ticket's log


class _StdoutTee:
    """Proxy over a stdout object that also fans writes into a per-thread buffer."""

    def __init__(self, real):
        # Set via __dict__ to avoid __getattr__ recursion during init.
        self.__dict__['_real'] = real
        self.__dict__['_lock'] = threading.Lock()
        self.__dict__['_buffers'] = {}  # thread id -> io.StringIO

    def write(self, s):
        # Real stdout first — capture must never delay or block journal output.
        self._real.write(s)
        try:
            tid = threading.get_ident()
            with self._lock:
                buf = self._buffers.get(tid)
                if buf is not None:
                    buf.write(s)
        except Exception:
            pass  # never let capture break printing
        return len(s) if isinstance(s, str) else None

    def flush(self):
        try:
            self._real.flush()
        except Exception:
            pass

    def register(self):
        try:
            with self._lock:
                self._buffers[threading.get_ident()] = io.StringIO()
        except Exception:
            pass

    def snapshot_reset(self) -> str:
        """Return this thread's captured text so far and reset its buffer."""
        try:
            tid = threading.get_ident()
            with self._lock:
                buf = self._buffers.get(tid)
                if buf is None:
                    return ''
                text = buf.getvalue()
                self._buffers[tid] = io.StringIO()
            if len(text) > _TEE_LOG_CAP:
                text = text[-_TEE_LOG_CAP:]
            return text
        except Exception:
            return ''

    def unregister(self):
        try:
            with self._lock:
                self._buffers.pop(threading.get_ident(), None)
        except Exception:
            pass

    def __getattr__(self, name):
        # Only reached for attrs not on the proxy (e.g. .fileno, .isatty, .buffer).
        return getattr(self.__dict__['_real'], name)


_STDOUT_TEE: '_StdoutTee | None' = None


def _install_stdout_tee() -> None:
    """Wrap sys.stdout with the tee, once. Idempotent."""
    global _STDOUT_TEE
    if isinstance(sys.stdout, _StdoutTee):
        _STDOUT_TEE = sys.stdout
        return
    _STDOUT_TEE = _StdoutTee(sys.stdout)
    sys.stdout = _STDOUT_TEE


def _tee_register() -> None:
    if _STDOUT_TEE is not None:
        _STDOUT_TEE.register()


def _tee_snapshot_reset() -> str:
    return _STDOUT_TEE.snapshot_reset() if _STDOUT_TEE is not None else ''


def _tee_unregister() -> None:
    if _STDOUT_TEE is not None:
        _STDOUT_TEE.unregister()


_install_stdout_tee()


# Which claim endpoint + orchestration command the runner uses. Defaults to the
# v2 pair: prereq-aware claiming (dependent tickets wait for a later poll) +
# /run-tickets-server-v2 (no auto-continue). Each dependency level runs in a
# fresh session, so orchestrator context never balloons.
#
# To roll back to the proven legacy pair, set these in the systemd service:
#   Environment=VARIC_NEXT_JOB_PATH=/api/devtools/runner/next-job/
#   Environment=VARIC_RUN_COMMAND=/run-tickets-server
NEXT_JOB_PATH = _runner_env('NEXT_JOB_PATH', '/api/devtools/runner/next-job-v2/')

# FB-27/FB-30: what THIS runner can safely be handed, sent as `?caps=` on every claim.
# The control plane withholds work that needs a capability we don't advertise, instead of
# trusting a version number the runner never reads. `user-branch` = "I understand that
# base_branch may be a ref the user owns: I will attach a worktree to it without `-B`, never
# rebase it, never fast-forward the target onto it, and never auto-resolve a conflict on it."
# Adding a capability here is a promise about behaviour — never add one speculatively.
# `endpoint` = "pi is installed: I can run a model on the project's own server".
RUNNER_CAPS = ('user-branch', 'deliver', 'stop')  # `stop`: see runner/stop.py
RUNNER_CAPS += ('endpoint',) if _rt_pi.RUNTIME.available() else ()
CAPS_PARAM = {'caps': ','.join(RUNNER_CAPS)}
RUN_COMMAND = _runner_env('RUN_COMMAND', '/run-tickets-server-v2')

# 'python' → Python-dispatch orchestrator (DEFAULT). The Intelligence Level tiers only
#            apply on this path; low is the cheapest python behavior.
# 'llm'    → legacy single orchestrator (the harness writer) via RUN_COMMAND (explicit escape hatch only;
#            ignores the tier). Set VARIC_ORCHESTRATOR=llm to fall back.
ORCHESTRATOR = _runner_env('ORCHESTRATOR', 'python')

# 'python' → trust Haiku worker + Python lint (default, cheapest)
# 'haiku'  → add a read-only Haiku verifier for backend tickets
VERIFY_MODE = _runner_env('VERIFY', 'python')

# '1' → inject a grep-based "start here" file map into the worker prompt so it
#       skips the explore-to-find-the-file turns (the dominant cost driver).
#       Additive hint only — the worker keeps all tools and can read anything.
CONTEXT_PACK = _runner_env('CONTEXT_PACK', '1')

# '1' → run the worker with `claude --bare`, which skips CLAUDE.md auto-discovery
#       (the large routing-focused project CLAUDE.md is irrelevant to a headless
#       implementer and otherwise re-loads into context every turn). Off by default
#       until A/B-validated for quality.
BARE_WORKER = _runner_env('BARE_WORKER', '0')

# '1' → route simple tickets through a one-shot fast path (single claude call, no
#       agent loop) instead of the full worker. Falls back to the agent loop if the
#       ticket looks complex, or if the one-shot edit doesn't apply cleanly — so
#       quality cannot regress. Off by default.
FAST_PATH = _runner_env('FAST_PATH', '0')

# '1' → preview-seeded tickets (created by seed_build from an APPROVED UX/web preview —
#       the preview WAS the review gate) skip the tier's LLM review passes (sherlock
#       pre-map / bughunter / architect) and run a deterministic build gate instead.
#       Per-ticket: normal tickets in the same claim keep the full pipeline untouched.
#       Kill-switch: set to '0' to route seeded tickets through the full tier pipeline.

# '1' → per-claim warm-up of the shared per-project clone's node_modules
#       (_ensure_clone_deps) so the seeded build gate can borrow it instantly at gate
#       time. Kill-switch: '0' = no clone install ever runs (the gate then honest-skips
#       with 'deps unavailable'). Always inert under VARIC_LOCAL_REPO.
WARM_DEPS = _runner_env('WARM_DEPS', '1')

# '1' → run the deterministic build gate on EVERY ticket, not only preview-seeded ones.
#
# Until 2026-08-17 the pipeline BUILT code and REVIEWED it and never RAN it: the worker is
# explicitly told not to run build/install/lint/test commands, and `_build_gate` fired
# only behind the fast lane. So a normal ticket was written, read by LLM review passes, and
# shipped — five tickets once shipped a Firebase login with `&`-nesting CSS and no PostCSS
# config, which Review later found BY READING. A build catches that definitively, in seconds,
# for no tokens.
#
# BASELINED, which is the part that makes it safe to turn on: a failure is only blamed on the
# ticket when the build PASSED at the pre-implementation head. A repo whose build was already
# broken would otherwise fail every ticket forever, and the gate would be turned off within a
# day — which is how a gate stops existing. Kill-switch: '0'.
BUILD_GATE_ALL = _runner_env('BUILD_GATE_ALL', '1')

# '1' → work on the server-provided shared base branch for the whole run-all drain
#       (every claim/level branches off it and merges back), so dependent tickets see
#       their prerequisites' merged code and the run produces ONE PR. Falls back to the
#       per-job branch (legacy) when off or when the claim has no base_branch.
BASE_BRANCH = _runner_env('BASE_BRANCH', '0')

# ReasoningBank (per-project learned lessons). FLEET MASTER KILL: '0' forces the per-run
# mode to 'off' regardless of the per-project setting stamped on the claim (reasoningbank_mode
# off|shadow|on). '1' (default) defers to the claimed mode — which itself defaults to SHADOW
# (capture + compute-recall, NO inject). See _implement_batch for the per-mode behavior.
REASONINGBANK = _runner_env('REASONINGBANK', '1')
# '1' → after a ticket, spend ONE cheap LLM call to distill 2-3 generalized lessons from
#       the result+reviews (in addition to the free deterministic lessons). Fail-soft.
LESSON_DISTILL = _runner_env('LESSON_DISTILL', '1')
# Distillation uses the run's own vendor's cheapest model (`lessons._lesson_distill_model`).

# '1' → compose auto-detected per-project stack packs (services/runner/packs/*.md) onto the
#       worker prompt when the repo matches a pack's detect_glob+detect_substring. Fail-soft.
PACKS = _runner_env('PACKS', '1')

# The claim's harness is the only source of a model. Nothing selected runs nothing.
from llm_core.runtime.scrub import NO_AI as NO_MODEL  # noqa: E402

# Personas a harness may pin to a specific model (agent_models on the wire).
_HARNESS_PERSONAS = ('sherlock', 'bughunter', 'architect')


def _harness_to_config(harness: dict) -> dict:
    """Map the control-plane harness wire dict to the run config. The caller has refused a
    harness that names no worker or review model (`NO_MODEL`).

    Wire shape: {"name", "worker_model", "review_model", "worker_effort", "review_effort",
     "premap_enabled", "arch_review_enabled", "agent_models": {persona: model-id}}.
    Efforts fall back to None (the model's own default — FB-19)."""

    def _pick(v, default):
        return v if isinstance(v, str) and v else default

    worker = harness['worker_model']
    review_model = harness['review_model']

    am = harness.get('agent_models')
    agent_models = {
        k: v
        for k, v in (am.items() if isinstance(am, dict) else ())
        if k in _HARNESS_PERSONAS and isinstance(v, str) and v
    }

    return {
        'worker': worker,
        'review_model': review_model,
        # Per-slot reasoning effort. Passed VERBATIM to run_model's `effort`
        # kwarg — the runtime adapter is the validator (runtime_codex and
        # runtime_claude each apply only their model's own catalog ladder;
        # dialects with no knob drop it silently via _DIALECT_SPECIFIC_KWARGS),
        # so a stale control-plane value degrades to "no flag", never a crash.
        'worker_effort': _pick(harness.get('worker_effort'), None),
        'review_effort': _pick(harness.get('review_effort'), None),
        'review': 'bughunter',
        'premap': 'sherlock' if harness.get('premap_enabled') else None,
        'arch_review': 'architect' if harness.get('arch_review_enabled') else None,
        'agent_models': agent_models,
    }


def _review_stage_effort(
    stage_model: str, review_model: str, review_effort: str | None
) -> str | None:
    """FB-19 identity gate: review_effort belongs to the REVIEW MODEL, so a
    stage runs with it only when it actually runs on that model — a per-agent
    override pin is model-only (matching the UI)."""
    return review_effort if stage_model == review_model else None


# Slim, worker-specific context injected via --append-system-prompt when running
# the worker in --bare mode (which skips the large routing-focused CLAUDE.md).
_WORKER_CONTEXT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'worker-context.md')


def _worker_context_text() -> str:
    try:
        with open(_WORKER_CONTEXT_FILE) as f:
            return f.read()
    except OSError:
        return ''


def _load_persona(name: str) -> str | None:
    """Load a persona body from the runner's OWN repo .claude/agents/{name}.md, stripping
    YAML frontmatter. __file__-relative (NOT REPO_ROOT, which gets reassigned under
    PER_PROJECT_REPO). Tries both layouts so the grouping move can't silently disable
    personas: services/runner/ → repo root is ../.. (current), runner/ → repo root is ..
    (legacy, pre-2026-06-24 grouping). Returns None if missing/unreadable/empty.

    NOTE: the 2026-06-24 monorepo grouping (runner/ → services/runner/) made the old
    single-'..' path resolve to services/.claude/agents/ (nonexistent), which silently
    disabled sherlock pre-map + bughunter/architect review + auditor scan. The ../.. branch
    restores them."""
    here = os.path.dirname(os.path.abspath(__file__))
    text = None
    for parents in (('..', '..'), ('..',)):
        path = os.path.join(here, *parents, '.claude', 'agents', f'{name}.md')
        try:
            with open(path) as f:
                text = f.read()
            break
        except OSError:
            continue
    if text is None:
        return None
    if text.startswith('---'):
        parts = text.split('\n---', 1)
        if len(parts) == 2:
            text = parts[1].lstrip('-\n')
    body = text.strip()
    return body or None


# Bughunter persona for the tier-gated adversarial review (PR 2a). Loaded once; if the
# file is missing the review is skipped (see run_chain) rather than crashing the run.
_BUGHUNTER_PERSONA = _load_persona('bughunter')
if _BUGHUNTER_PERSONA is None:
    print(
        '[varic-runner] WARNING: bughunter persona unavailable — adversarial review disabled.',
        flush=True,
    )

# Sherlock (read-only pre-map) and architect (cross-cutting review) personas for the
# upper tiers (PR 2b). Loaded once; missing files disable the respective pass rather
# than crashing the run (see run_chain).
_SHERLOCK_PERSONA = _load_persona('sherlock')
if _SHERLOCK_PERSONA is None:
    print('[varic-runner] WARNING: sherlock persona unavailable — pre-map disabled.', flush=True)
_ARCHITECT_PERSONA = _load_persona('architect')
if _ARCHITECT_PERSONA is None:
    print(
        '[varic-runner] WARNING: architect persona unavailable — architecture review disabled.',
        flush=True,
    )

# Auditor (read-only codebase rule-scanner) for the codebase-rulebook scan (M2). Loaded
# once; if missing, the scan loop skips claiming (the auditor body is required to scan).
_AUDITOR_PERSONA = _load_persona('auditor')
if _AUDITOR_PERSONA is None:
    print(
        '[varic-runner] WARNING: auditor persona unavailable — rulebook scan disabled.', flush=True
    )

# Master kill-switch (architect follow-up). The _load_persona path fix re-enabled the
# sherlock pre-map + bughunter/architect review + auditor rulebook scan that were silently
# dead since the 2026-06-24 grouping move — restoring designed behavior, but also restoring
# upper-tier LLM cost/latency. VARIC_PERSONAS=0 turns all four passes back off at RUNTIME
# (no redeploy, no file deletion) by nulling the bodies: every downstream call site already
# guards on `is not None`, so this is the single, side-effect-free off-switch. Reviews are
# advisory (lint is the only hard merge gate), so toggling this never blocks a PR either way.
if _runner_env('PERSONAS', '1') != '1':
    print(
        '[varic-runner] VARIC_PERSONAS=0 — sherlock pre-map + bughunter/architect review '
        '+ auditor scan disabled at runtime.',
        flush=True,
    )
    _BUGHUNTER_PERSONA = None
    _SHERLOCK_PERSONA = None
    _ARCHITECT_PERSONA = None
    _AUDITOR_PERSONA = None


# ─── Per-project packs (Enhancement #3) ──────────────────────────────────────
#
# A "pack" = a stack-detected guidance bundle (one services/runner/packs/*.md file
# with YAML-ish frontmatter + a markdown body) that is COMPOSED onto the base
# persona when the customer's repo matches — never edited into the base persona.
# Loaded once from the runner's OWN repo (mirrors _SHERLOCK_PERSONA), then per-repo
# detection globs the worktree for `detect_glob` files containing `detect_substring`.
# Prompt-only and fully fail-soft: any error skips the pack, never blocks a PR run.
_PACKS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'packs')
_PACKS_CACHE = None


def _parse_pack(text: str) -> dict | None:
    """Parse one pack .md (frontmatter + body) into a normalized dict, or None if
    malformed/empty. Never raises."""
    try:
        lines = text.splitlines()
        if not lines or lines[0].strip() != '---':
            return None
        i = 1
        while i < len(lines) and lines[i].strip() != '---':
            i += 1
        frontmatter, body = '\n'.join(lines[1:i]), '\n'.join(lines[i + 1 :])
        meta = {}
        for line in frontmatter.splitlines():
            if ':' not in line:
                continue
            key, value = line.split(':', 1)
            meta[key.strip()] = value.strip().strip('"\'')
        pack = {
            'name': meta.get('name', ''),
            'detect_glob': meta.get('detect_glob', ''),
            'detect_substring': meta.get('detect_substring', ''),
            'applies_to': meta.get('applies_to', ''),
            'body': body.strip(),
        }
        if not pack['name'] or not pack['body']:
            return None
        return pack
    except Exception:
        return None


def _load_packs() -> list[dict]:
    """Load + cache every services/runner/packs/*.md once. A bad/unreadable file is
    skipped; a missing/garbage dir yields []. Never raises."""
    global _PACKS_CACHE
    if isinstance(_PACKS_CACHE, list):
        return _PACKS_CACHE
    try:
        packs = []
        for file_path in sorted(glob.glob(os.path.join(_PACKS_DIR, '*.md'))):
            try:
                with open(file_path, errors='ignore') as f:
                    pack = _parse_pack(f.read())
                if pack:
                    packs.append(pack)
            except Exception:
                continue
        _PACKS_CACHE = packs
    except Exception:
        _PACKS_CACHE = []
    return _PACKS_CACHE


def _detect_packs(worktree_path: str, agent: str = '') -> list[dict]:
    """Return the packs that apply to this worktree: detect_glob matches (excluding
    node_modules/.git, capped at 50) AND some matched file contains detect_substring.
    Honors applies_to (blank pack applies_to = all agents). A blank `agent` arg bypasses
    the applies_to gate (repo-level detection). Fully fail-soft — returns what matched."""
    result = []
    try:
        for pack in _load_packs():
            try:
                if agent and pack['applies_to'] and pack['applies_to'] != agent:
                    continue
                pattern = os.path.join(worktree_path, pack['detect_glob'])
                matched = glob.glob(pattern, recursive=True)
                matched = [
                    p
                    for p in matched
                    if 'node_modules' not in p.split(os.sep) and '.git' not in p.split(os.sep)
                ][:50]
                sub = pack['detect_substring']
                if not sub:
                    if matched:
                        result.append(pack)
                    continue
                for p in matched:
                    try:
                        with open(p, errors='ignore') as f:
                            if sub in f.read():
                                result.append(pack)
                                break
                    except Exception:
                        continue
            except Exception:
                continue
    except Exception:
        pass
    return result


def render_packs(packs: list[dict]) -> str:
    """Render detected packs into a labeled prompt block (capped ~6000 chars). '' if none."""
    if not packs:
        return ''
    out = (
        'STACK PACKS (auto-detected for this repo — compose these with your base role, '
        'do not ignore them):\n\n'
    )
    out += '\n\n'.join(f'## {pack["name"]}\n{pack["body"]}' for pack in packs)
    if len(out) > 6000:
        out = out[:6000] + '\n[... packs truncated at 6000 chars ...]'
    return out


def _parse_review_issues(text: str) -> list[str]:
    """Parse the <<<ISSUES>>>...<<<END>>> block from reviewer output into a list of
    concrete issue strings. NONE / no-block → []. Preserves original issue text case."""
    m = re.search(r'<<<ISSUES>>>(.*?)<<<END>>>', text, re.DOTALL)
    if not m:
        return []
    issues = []
    for line in m.group(1).splitlines():
        line = line.strip()
        if not line or line.upper() == 'NONE':
            continue
        issues.append(line)
    return issues


def _is_cross_cutting(files: list[str]) -> bool:
    """Cross-cutting gate for the architect review (PR 2b): True when the change spans
    more than one top-level component (e.g. backend/ + frontend/) or touches more than
    five files. Empty/short single-component changes are local — skip the review."""
    if not files:
        return False
    if len(files) > 5:
        return True
    # lstrip('/') so an accidental absolute path doesn't collapse to a '' component
    # (which would silently make distinct components look like one).
    return len({f.lstrip('/').split('/')[0] for f in files}) > 1


def _git(args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(['git'] + args, capture_output=True, text=True, check=check)


def _ensure_repo_has_commit(default_branch: str = '') -> str | None:
    """Make an unborn-HEAD repo usable as a worktree base without ever touching user
    state. `git worktree add ... HEAD` fails on an unborn HEAD with
    `fatal: not a valid object name: 'HEAD'`. A genuinely zero-commit repo (no commits
    on ANY local or remote ref) gets ONE seed commit built from pure plumbing:
    hash-object(empty tree) -> commit-tree -> update-ref HEAD. Plumbing runs no hooks
    and never reads the index, so a hostile core.hooksPath or staged-but-uncommitted
    files (git init + git add .env) can never leak into the seed; commit.gpgsign is
    forced off (commit-tree honors it since git 2.9 — a pinentry prompt would hang the
    run). When `default_branch` is given the seed lands on refs/heads/{default_branch}
    (symbolic-ref before update-ref) so ship/PR targets exist even when `git init`
    left the unborn branch on master. Three unborn-HEAD states, only one seeds:
      (1) local commits on other branches/tags (git checkout --orphan) -> refuse —
          never commit the user's staged work;
      (2) no local commits but remote refs have commits (fetched clone of an empty
          repo that later gained a README on origin) -> no seed (unrelated history
          would wedge future syncs) — worktree setup uses the remote ref via
          _unborn_head_fallback;
      (3) nothing anywhere -> seed.
    Returns None on success/no-op, else a diagnostic string the caller prepends to the
    job fail_log if worktree-add still fails. Idempotent; concurrent first-runs are
    bounded by git's ref locking (worst case a loud update-ref failure, never
    corruption). Called on LOCAL delivery only — cloud-from-scratch is Phase 2.
    Seeding (not `worktree add --orphan`) is deliberate: --orphan needs git >= 2.42;
    the runner box has 2.34."""
    if _git(['rev-parse', '--verify', 'HEAD'], check=False).returncode == 0:
        return None
    local = _git(['rev-list', '-n', '1', '--branches', '--tags'], check=False)
    if local.returncode != 0 or local.stdout.strip():
        diag = (
            'unborn HEAD but local commits exist on other branches/tags (orphan-branch checkout?) — not seeding'
            if local.returncode == 0
            else f'unborn HEAD and ref survey failed — not seeding: {local.stderr.strip()}'
        )
        print(f'[varic-runner] {diag}', flush=True)
        return diag
    remote = _git(['rev-list', '-n', '1', '--remotes'], check=False)
    if remote.returncode != 0 or remote.stdout.strip():
        diag = (
            'unborn HEAD but origin already has commits (fetched empty-repo clone) — not seeding '
            '(seeding would create unrelated history); worktree base must be a remote ref'
            if remote.returncode == 0
            else f'unborn HEAD and remote-ref survey failed — not seeding: {remote.stderr.strip()}'
        )
        print(f'[varic-runner] {diag}', flush=True)
        return diag
    idents: list[str] = []
    for key, fallback in (('user.email', 'runner@varic.ai'), ('user.name', 'varic-runner')):
        # Fill only the missing field so a configured user still authors their own
        # commit; commit-tree refuses without an identity and an empty desktop clone
        # often has none.
        if not _git(['config', key], check=False).stdout.strip():
            idents += ['-c', f'{key}={fallback}']
    if default_branch:
        _git(['symbolic-ref', 'HEAD', f'refs/heads/{default_branch}'], check=False)
    tree = _git(['hash-object', '-w', '-t', 'tree', os.devnull], check=False)
    if tree.returncode != 0:
        diag = f'could not seed initial commit (empty tree): {tree.stderr.strip()}'
        print(f'[varic-runner] Warning: {diag}', flush=True)
        return diag
    commit = _git(
        idents
        + [
            '-c',
            'commit.gpgsign=false',
            'commit-tree',
            tree.stdout.strip(),
            '-m',
            'Initial commit',
        ],
        check=False,
    )
    if commit.returncode != 0:
        diag = f'could not seed initial commit (commit-tree): {commit.stderr.strip()}'
        print(f'[varic-runner] Warning: {diag}', flush=True)
        return diag
    ref = _git(['update-ref', 'HEAD', commit.stdout.strip()], check=False)
    if ref.returncode != 0:
        diag = f'could not seed initial commit (update-ref): {ref.stderr.strip()}'
        print(f'[varic-runner] Warning: {diag}', flush=True)
        return diag
    print(
        '[varic-runner] Empty repo (zero commits) — seeded an initial commit so worktree setup has a base ref.',
        flush=True,
    )
    return None


def _unborn_head_fallback(candidates: list[str]) -> str | None:
    """Worktree base for the fetched-empty-clone case: HEAD is unborn but origin
    already has commits, so _ensure_repo_has_commit deliberately did not seed. Returns
    the first candidate remote ref that resolves, else None. Read-only — never checks
    out or moves the user's refs."""
    if _git(['rev-parse', '--verify', 'HEAD'], check=False).returncode == 0:
        return None
    for ref in candidates:
        if _git(['rev-parse', '--verify', ref], check=False).returncode == 0:
            return ref
    return None


# Invariant: the runner injects files into the customer's worktree but NEVER lets one it
# created reach the customer's repo/PR. We can't rely on the customer repo's .gitignore
# (it has no entry for our artifacts), so we write these patterns to the worktree's LOCAL
# git exclude (.git/info/exclude) — never committed, repo-agnostic, and it blocks
# `git add -A` on every orchestrator path.
_RUNNER_INJECTED_PATTERNS = [
    '.varic-askpass.sh',  # runner GIT_ASKPASS helper
    'node_modules/',  # runner symlinks shared node_modules for the build check
    'node_modules',  # no-slash twin: a trailing-slash git pattern matches DIRECTORIES
    # only, never a SYMLINK — a borrowed symlink would be swept into the PR by git add -A
    'CODEBASE_RULEBOOK.md',  # DB-rendered per-project rulebook export (never the customer's)
    '/.env',  # project env written from the CLAIM on cloud runs (_write_claim_app_env).
    # Real secret material: swept by _protect_worktree and recognised by the unstage
    # guard on every repo, not only those whose .gitignore happens to list it. (A LOCAL
    # run's copied .env is the user's own and already ignored in their checkout.)
    # ROOT-ANCHORED, and the '/' prefix is deliberate: this list feeds TWO consumers —
    # the unstage matcher below AND `.git/info/exclude` via _protect_worktree. A './'
    # prefix anchors correctly in the matcher but is INVALID gitignore (a slash makes it
    # path-anchored, so git looks for a directory literally named '.'), which silently
    # un-excluded .env everywhere (PR #451 review 4 — a security regression I added in
    # review 3's fix); a bare '.env' is basename-matched at EVERY depth, so a customer's
    # own services/api/.env was reset out of THEIR commit and reported as a runner
    # artifact — the same defect already fixed once for the materialised names (PR #451
    # review 3).
    '.varic_record/',  # QUARANTINE: mark screenshots (mark_assets.py §7) + setup's replay
    '.varic_record',  # cache. Was `.varic/` until 2026-09-20, when that became the folder
    # varic writes for the person to KEEP; one prefix cannot mean commit-this and never-commit.
]


# Closes a runner-written block in `.git/info/exclude`: a gitignore comment (so git ignores
# it) that says where our lines stop and the developer's begin. Nothing reads it any more —
# the sweep that did is gone, see `_append_worktree_excludes` — but it is still WRITTEN,
# because a block whose extent is unmarked is what made every previous attempt at that sweep
# guess wrong, and a future one deserves the boundary already in the file.
_EXCLUDE_END_MARKER = '# varic: end'


def _append_worktree_excludes(worktree_path: str, patterns: list[str], header: str) -> str:
    """Append `patterns` to the worktree's LOCAL git exclude (.git/info/exclude) and return
    the exclude path ('' on failure). Idempotent (check-before-add). Resolves the common dir
    via git so it is correct in both normal and PER_PROJECT_REPO (customer clone) modes, and
    so ONE call at the run worktree covers every sub-worktree (shared common .git)."""
    res = _git(['-C', worktree_path, 'rev-parse', '--git-common-dir'], check=False)
    if res.returncode != 0:
        print(
            f'[varic-runner] Warning: could not resolve git-common-dir for {worktree_path}: {res.stderr.strip()}',
            flush=True,
        )
        return ''
    # LOCKED, because this is now a read-modify-write on a file EVERY worktree shares.
    # `.git/info/exclude` lives in the git common dir — the docstring below says so — and
    # runs are threaded (`ThreadPoolExecutor(max_workers=max_concurrency)`) with this
    # called per job. Once the supersede sweep was wired into `_protect_worktree` (every
    # run, not just the rare claim-env path), two same-project cells could interleave:
    # A reads, B appends its whole pattern block, A writes back `kept` from its pre-B
    # snapshot — and B's lines vanish while B has already logged "Worktree protected".
    # B's `git add -A` then sweeps the injected node_modules symlink and the rendered
    # rulebook into the customer's PR. An append-only helper tolerated that race; a
    # rewriting one does not. (PR #451 review 7)
    common = res.stdout.strip()
    if not os.path.isabs(common):
        common = os.path.normpath(os.path.join(worktree_path, common))
    exclude_path = os.path.join(common, 'info', 'exclude')
    os.makedirs(os.path.dirname(exclude_path), exist_ok=True)
    # The open() is INSIDE the try: `_protect_worktree` wraps its call in a blanket except
    # but `_write_claim_app_env` does not, and that is the security-critical caller — a
    # `.git/info` we cannot write to must degrade to unlocked, never raise there.
    # The lock file is left in place deliberately: unlinking it races another holder.
    lock_path = exclude_path + '.varic-lock'
    _lock = None
    try:
        _lock = open(lock_path, 'w')
        fcntl.flock(_lock, fcntl.LOCK_EX)
    except (OSError, AttributeError):
        pass  # best-effort: a lock we cannot take must not stop the protection
    try:
        return _append_worktree_excludes_locked(exclude_path, patterns, header)
    finally:
        if _lock is not None:
            try:
                _lock.close()
            except OSError:
                pass


def _append_worktree_excludes_locked(exclude_path: str, patterns: list[str], header: str) -> str:
    """The read-modify-write itself. Split out so the lock above has one obvious extent
    and every early return inside stays under it."""
    existing = ''
    if os.path.exists(exclude_path):
        # newline='' — universal-newline translation would turn a Windows-authored file's
        # CRLF into LF at READ time, so the rewrite below could never preserve what it
        # never saw. The desktop app ships to Windows, and these are lines we promise not
        # to touch. (PR #451 review 8)
        with open(exclude_path, newline='') as f:
            existing = f.read()
    # THIS FUNCTION ONLY APPENDS. It briefly also REMOVED superseded patterns (a stale
    # bare `.env`, which basename-matches at every depth and over-excludes a customer's
    # own `services/api/.env`). That removal is deleted, deliberately, and must not come
    # back: `.git/info/exclude` is the DEVELOPER'S private per-clone ignore file, and we
    # cannot tell our stale line from an identical one they wrote — three successive
    # guesses (delete anywhere; protect the last line; prove ownership by closure) each
    # shipped with a hole, and the first would have deleted real lines from this repo's
    # own exclude file (`.env` under a `# claude-code-runtime` header that isn't ours).
    # Removal also buys almost nothing: the security property — the runner's root `.env`
    # is never committable — comes from ADDING `/.env` to `_RUNNER_INJECTED_PATTERNS`,
    # stale line or not; a leftover bare `.env` is OVER-exclusion, a nuisance, not a
    # leak. Exposure was a handful of dev machines (never on `main`). A clone that wants
    # the stale line gone removes it by hand; the runner will not reach into that file.
    # (PR #451 review 9 — nine rounds; two thirds of the findings in rounds 6-9 were in
    # the removal path. None were ever in the append path.)
    to_add = [p for p in patterns if p not in existing.split('\n')]
    # THE MARKER IS WRITTEN ONLY AS PART OF OUR OWN BLOCK, never appended on its own to
    # close someone else's tail. The review asked for a marker even when `to_add` is empty
    # (legacy migration) — implemented, then the hole reproduced: a bare marker CLOSES
    # whatever region was open at EOF, which on a legacy file is the old unterminated
    # block *containing whatever the developer appended*; the next pass would read that
    # as proof of ownership and delete their line. The marker is evidence that WE wrote
    # the lines above it. Migration is not needed for safety: unproven regions are never
    # swept at all now, the stale token in them stays inert beside its correct twin, and
    # every block written from here on carries its own marker. (PR #451 review 8)
    if to_add:
        with open(exclude_path, 'a') as f:
            if existing and not existing.endswith('\n'):
                f.write('\n')
            f.write(f'# {header}\n')
            f.write('\n'.join(to_add) + '\n')
            # CLOSE THE BLOCK. Without this nothing said where our region ended, so the
            # next pass treated everything after it — including whatever the developer
            # appended — as ours to delete. (PR #451 review 7)
            f.write(f'{_EXCLUDE_END_MARKER}\n')
    return exclude_path


def _protect_worktree(worktree_path: str) -> None:
    """Append the runner's injected-artifact patterns to the worktree's local git exclude
    so `git add -A` can never sweep them into the customer's PR. Best-effort: any failure
    logs and proceeds."""
    try:
        exclude_path = _append_worktree_excludes(
            worktree_path,
            _RUNNER_INJECTED_PATTERNS,
            'varic-runner: never commit runner-injected artifacts',
        )
        if exclude_path:
            print(
                f'[varic-runner] Worktree protected ({len(_RUNNER_INJECTED_PATTERNS)} exclude pattern(s)): {exclude_path}',
                flush=True,
            )
    except Exception as exc:
        print(
            f'[varic-runner] Warning: could not protect worktree {worktree_path}: {exc!r}',
            flush=True,
        )


# The app's OWN config, which git deliberately never carries and a build genuinely needs.
#
# Worktree isolation exists to stop the AGENT COMMITTING junk — that is what
# .git/info/exclude + _RUNNER_INJECTED_PATTERNS are for. It was never meant to hide a
# project's own config from its own build. On the user's machine, in the user's repo,
# with the user's file sitting right there, a build that cannot read `.env.local` is
# simply broken: the ticket says "create .env.local with real credentials", the user
# does exactly that, and the run still cannot authenticate because a fresh `git worktree`
# checks out TRACKED files only. So on LOCAL delivery the runner carries them across.
#
# Allowlist, not a sweep: "copy the ignored files" would drag node_modules, dist/,
# .next/, coverage/ and whatever else this user ignores into every worktree. Only these
# names, only at the repo ROOT, only when git says they are actually ignored:
#   - .env / .env.local            — the two universal ones
#   - .env.<mode>.local            — Vite/CRA/Next convention for the machine-local file
# Deliberately NOT `.env.<mode>` (`.env.development`, `.env.production`): those are the
# COMMITTED half of that convention, so they arrive via the checkout, and a copy would
# clobber the branch's own version with whatever the user's checkout happens to hold.
_LOCAL_ENV_EXACT = ('.env', '.env.local')
_LOCAL_ENV_GLOBS = ('.env.*.local',)

# Names actually copied this process, so `_unstage_injected_artifacts` can catch a
# `git add -f .env.local` that the exclude rules cannot stop. The repo's own .gitignore
# already covers these (that is the precondition for copying them at all) — this is the
# belt to that braces, because the file being copied is by definition a secret.
# Repo-ROOT-relative names of env files this process copied into a worktree. Cleared at
# the start of every materialisation: the runner is a long-lived process serving many
# claims, and a name left here from an earlier ticket made the unstage guard keep
# resetting that path — in a DIFFERENT project — for the rest of the process's life.
_MATERIALISED_ENV_FILES: set[str] = set()


def _is_env_shaped(name: str) -> bool:
    return name in _LOCAL_ENV_EXACT or any(fnmatch.fnmatch(name, g) for g in _LOCAL_ENV_GLOBS)


def _path_is_tracked(root: str, rel: str) -> bool:
    """Is `rel` already tracked by git in `root`?

    A tracked path cannot be excluded — `.git/info/exclude` only affects UNtracked files
    — so writing a secret into one is committable no matter what the exclude says. This
    is the question the first version of the guard forgot to ask."""
    res = _git(['-C', root, 'ls-files', '--error-unmatch', '--', rel], check=False)
    return res.returncode == 0


def _path_is_git_ignored(root: str, rel: str) -> bool:
    """Does git already ignore `rel` inside `root`? Used as the SECOND of two ways a
    secret may be made uncommittable — the repo's own .gitignore is as good as our
    exclude pin, and a repo that already ignores `.env` must not be refused."""
    res = _git(['-C', root, 'check-ignore', '-q', '--', rel], check=False)
    return res.returncode == 0


def _write_claim_app_env(dest_root: str, app_env: dict) -> list[str]:
    """Write the CLAIM's `app_env` into the worktree's `.env`, and return the names.

    The cloud twin of `_materialise_local_env_files`. A local run copies the user's own
    env files off their checkout; a cloud run has no checkout to copy from, so the
    control plane sends the project's configured env on the claim and this writes it
    where a build tool will actually look. Before this, `app_env` reached PREVIEW only:
    a project could configure its credentials, watch the preview work, and have every
    run fail to authenticate with nothing saying why.

    A TRACKED `.env` IS REFUSED OUTRIGHT — not appended to. `.git/info/exclude` is inert for
    a path git already tracks, so anything written there is committable no matter what the
    exclude says, and appending under a marked block put live credentials into a file
    `git add -A` stages. The branch's own `.env` is branch CONTENT and the run builds what
    the branch says; the claim's vars are dropped, loudly, and the run continues without
    them. Returns [] in that case — a caller that needs to know whether the env landed must
    check the return value, not assume. (PR #451 reviews 3 and 4.)

    On an UNTRACKED `.env` the claim's vars are appended under a marked block, so a file
    the run itself created earlier keeps both halves with each origin readable.

    Names are logged, values NEVER — the R148 discipline. A run that cannot
    authenticate needs a human to see WHICH variable was missing; nothing needs its
    value in a log we collect.

    Best-effort: a failure is a WARNING. A run that could have proceeded without
    credentials must not die because a config file would not write."""
    if not app_env:
        return []
    names = sorted(str(k) for k in app_env if str(k).strip())
    if not names:
        return []
    path = os.path.join(dest_root, '.env')
    # UNCOMMITTABLE BEFORE IT EXISTS. This writes REAL secret material — `app_env` is
    # encrypted at rest and write-only in the UI — and the first version of this function
    # did none of what its local sibling does: no exclude pin, `.env` absent from
    # `_RUNNER_INJECTED_PATTERNS`, and its only registration a name in a set that the
    # unstage guard consults AFTER the ticket loop. `git add -A` runs inside that loop and
    # `_commit_on_behalf` runs another, so on any repo whose .gitignore does not list
    # `.env` the customer's live credentials were committed and pushed — and `git reset
    # HEAD` cannot unmake a commit. Reported on PR #451 review 2 as CRITICAL/security, on
    # code written an hour earlier. The pin goes in FIRST: if it cannot be written, the
    # secret is not written either.
    # A TRACKED `.env` CANNOT BE MADE UNCOMMITTABLE. `.git/info/exclude` is inert for a
    # path git already tracks, so the first version of this guard — which asked whether an
    # exclude line could be WRITTEN — passed, and then appended live credentials into a
    # tracked file that `git add -A` stages and the next commit bakes in. Refuse instead:
    # the branch shipping its own `.env` is branch CONTENT, and the run is supposed to
    # build what the branch says. (PR #451 review 3, CRITICAL)
    if _path_is_tracked(dest_root, '.env'):
        print(
            '[varic-runner] Refusing to write project env: `.env` is TRACKED in this '
            'repo, so it cannot be excluded and any write would be committable. The run '
            "continues WITHOUT the claim env — the branch's own .env is what it builds "
            'with. Configure secrets the runner may inject under a name the repo does '
            'not track.',
            flush=True,
        )
        return []
    # ROOT-ANCHORED, for the same reason `_RUNNER_INJECTED_PATTERNS` is. A bare `.env` is
    # basename-matched by git at EVERY depth, so this line — the one that makes our own
    # root `.env` safe — also silently excluded the customer's `services/api/.env` from
    # their own commit. That over-broad match was found and fixed twice already (the
    # pattern list, and the materialised names at `/{n}` below) and left standing HERE,
    # which is the whole shape of this review: the fix lands on the site the reviewer
    # named and its identical twin keeps the bug. (PR #451 review 5)
    _append_worktree_excludes(
        dest_root, ['/.env'], 'varic: project env injected at claim (never yours to commit)'
    )
    # ASK THE REAL QUESTION, AFTER the pin: not "could we write an exclude line" but "is
    # this path actually ignored now". Those are different questions and only the second
    # one is the safety property.
    if not _path_is_git_ignored(dest_root, '.env'):
        print(
            '[varic-runner] Refusing to write project env: could not make `.env` '
            'uncommittable in this worktree (no exclude pin, and the repo does not '
            'ignore it). The run continues WITHOUT the app env — a build that cannot '
            'authenticate is recoverable; a committed credential is not.',
            flush=True,
        )
        return []

    # QUOTED AND ESCAPED. Raw interpolation broke on the shapes projects actually
    # configure: a PEM or service-account JSON with literal newlines produced a file
    # whose second line was `-----BEGIN PRIVATE KEY-----`, which every dotenv parser
    # reads as a malformed entry — the build then fails for a reason no log explains.
    # Double-quoted with backslash, quote and newline escaped is the form dotenv,
    # Vite and Next all accept. Values are coerced to str: the claim is JSON, so a
    # numeric or boolean env would otherwise raise mid-write. (PR #451 review 2)
    def _env_literal(value) -> str:
        text = str(value)
        text = text.replace('\\', '\\\\').replace('"', '\\"')
        text = text.replace('\n', '\\n').replace('\r', '\\r')
        return f'"{text}"'

    body = '\n'.join(f'{n}={_env_literal(app_env[n])}' for n in names)
    block = '\n# --- varic: project env (from the claim) ---\n' + body + '\n'
    try:
        exists = os.path.exists(path)
        with open(path, 'a' if exists else 'w') as f:
            f.write(block if exists else block.lstrip('\n'))
        os.chmod(path, 0o600)
    except OSError as exc:
        print(
            f'[varic-runner] Warning: could not write project env into the worktree: {exc}',
            flush=True,
        )
        return []
    _MATERIALISED_ENV_FILES.add('.env')
    print(
        f'[varic-runner] Wrote {len(names)} project env var'
        f'{"" if len(names) == 1 else "s"} into the worktree .env: {", ".join(names)}',
        flush=True,
    )
    return names


def _materialise_local_env_files(src_root: str, dest_root: str) -> list[str]:
    """LOCAL DELIVERY ONLY. Copy the user's git-IGNORED, env-shaped, repo-ROOT files from
    their checkout (`src_root`) into a worktree (`dest_root`). Returns the names copied.

    Never on the cloud plane: a server clone has no user env files to copy, and the
    security posture there is different (the app's secrets belong in the per-project env
    UI, not on the build host's disk). Gated at the call site on `is_local_delivery`.

    Only copies what `git check-ignore` says is ignored — a TRACKED `.env` already arrives
    with the checkout and copying over it would clobber branch content with the user's
    working state. Logs every file BY NAME, never by value: a silent copy of a secret is
    worse than no copy at all. Best-effort throughout — a failure is a WARNING, never fatal.
    """
    # ACCUMULATES within a run; cleared once per CLAIM by `_run_cell`. It must not be
    # cleared here: this function is called again for every per-ticket sub-worktree, and
    # a name is only re-added on a SUCCESSFUL copy2. So clearing on entry meant one
    # incidental OSError on ticket 2 emptied the set while the parent worktree still held
    # the secret file — and `_unstage_injected_artifacts`, which runs once after the whole
    # ticket loop, no longer recognised it. An agent's `git add -f .env.local` in the
    # parent would then have survived to the push. Reported on PR #451; the clear was
    # itself a fix for cross-RUN leakage, and run scope is where it actually belongs.
    copied: list[str] = []
    try:
        candidates = sorted(
            n
            for n in os.listdir(src_root)
            if _is_env_shaped(n) and os.path.isfile(os.path.join(src_root, n))
        )
        for name in candidates:
            ignored = _git(['-C', src_root, 'check-ignore', '-q', '--', name], check=False)
            if ignored.returncode != 0:
                continue  # tracked or not ignored → the checkout already has the right one
            try:
                shutil.copy2(os.path.join(src_root, name), os.path.join(dest_root, name))
                # 0600 LIKE EVERY OTHER SECRET WRITE. `copy2` carries the SOURCE mode, and a
                # developer's own `.env.local` is routinely 0644 — so the copy the runner
                # made was world-readable on a shared build host while the claim-written
                # `.env` beside it was 0600. Same bytes, same danger, two policies; the
                # narrow mode was applied where a reviewer pointed and nowhere else.
                os.chmod(os.path.join(dest_root, name), 0o600)
            except OSError as exc:
                print(
                    f'[varic-runner] Warning: could not materialise {name} into the worktree: {exc}',
                    flush=True,
                )
                continue
            copied.append(name)
            _MATERIALISED_ENV_FILES.add(name)
        if copied:
            # NAMES ONLY. Never the contents.
            print(
                f'[varic-runner] Materialised {len(copied)} ignored env file'
                f'{"" if len(copied) == 1 else "s"} into the worktree: {", ".join(copied)}',
                flush=True,
            )
            # The repo's own .gitignore is what made these ignored in the SOURCE, and a
            # linked worktree shares that .gitignore (same tree) plus the same common
            # .git/info/exclude and the same global core.excludesFile — so they are already
            # uncommittable here. Verify rather than assume: anything git does NOT report as
            # ignored in the DESTINATION (e.g. ignored only via the user's global excludes in
            # an odd setup) gets pinned into this worktree's local exclude too.
            unguarded = [
                n
                for n in copied
                if _git(['-C', dest_root, 'check-ignore', '-q', '--', n], check=False).returncode
                != 0
            ]
            if unguarded:
                _append_worktree_excludes(
                    dest_root,
                    [f'/{n}' for n in unguarded],
                    'varic-runner: materialised env files — never commit',
                )
                print(
                    f'[varic-runner] Excluded materialised env file(s) not covered by the '
                    f'repo .gitignore: {", ".join(unguarded)}',
                    flush=True,
                )
    except Exception as exc:
        print(
            f'[varic-runner] Warning: could not materialise env files into {dest_root}: {exc!r}',
            flush=True,
        )
    return copied


def _carry_env_files_into(src_root: str, dest_root: str) -> list[str]:
    """Carry this run's materialised env files from the parent worktree into a per-ticket
    sub-worktree. Returns the names carried.

    EXTRACTED FROM `_run_cell` so it can be tested at all. It was fourteen lines inline in
    a function that needs a claim, a worker and a repo to reach, so its `chmod 0600` and its
    tracked-file guard were unpinned by construction — the review counted the mode as fixed
    on 4 of 4 write paths and pinned on 2, and this was one of the two. It runs on every
    cloud ticket. (PR #451 review 7)

    A DIRECT COPY, not the local materialiser. That function gates every file on
    `git check-ignore` in the SOURCE, so a claim-written `.env` reached sub-worktrees only
    when the repo already ignored it — the feature worked in the safe case and silently did
    not in the unsafe one. These files are ours: we wrote them into the parent this run and
    they are already uncommittable via the SHARED common .git. (PR #451 review 2)
    """
    carried: list[str] = []
    for name in sorted(_MATERIALISED_ENV_FILES):
        src = os.path.join(src_root, name)
        if not os.path.isfile(src):
            continue
        # NEVER over a TRACKED file. The sub-worktree is a fresh checkout, so if the branch
        # ships its own `.env` this copy would overwrite branch CONTENT with ambient config
        # — and the run is supposed to build what the branch says. (PR #451 review 3)
        if _path_is_tracked(dest_root, name):
            print(
                f'[varic-runner] Not carrying {name} into the ticket '
                f'worktree: the branch tracks its own.',
                flush=True,
            )
            continue
        try:
            shutil.copy2(src, os.path.join(dest_root, name))
            os.chmod(os.path.join(dest_root, name), 0o600)  # same secrets, same mode
            carried.append(name)
        except OSError as exc:
            print(
                f'[varic-runner] Warning: could not carry {name} into the ticket worktree: {exc}',
                flush=True,
            )
    return carried


def _inject_rulebook(dir_path: str, export_text: str) -> None:
    """Write the rendered rulebook export into `dir_path`/CODEBASE_RULEBOOK.md.

    Shared by the parent-worktree write and each sub-worktree write so they take one path.
    Two guards:
      - render-nothing fallback: empty export → write nothing.
      - never touch a TRACKED file: if the customer repo already tracks
        CODEBASE_RULEBOOK.md, .git/info/exclude does NOT untrack it, so overwriting would
        stage their tracked file and land our bytes in their PR. Skip injection there.
    """
    if not export_text:
        return
    # ONE tracked-predicate for the whole runner. This inlined its own `ls-files` call,
    # which is `_path_is_tracked` spelled a second time — and a predicate that exists twice
    # is a predicate that gets fixed once. (PR #451 review 5)
    if _path_is_tracked(dir_path, 'CODEBASE_RULEBOOK.md'):
        print(
            '[varic-runner] Warning: customer repo tracks CODEBASE_RULEBOOK.md; '
            f'skipping rulebook injection to avoid committing to their repo: {dir_path}',
            flush=True,
        )
        return
    try:
        with open(os.path.join(dir_path, 'CODEBASE_RULEBOOK.md'), 'w') as f:
            f.write(export_text)
    except Exception as exc:
        print(f'[varic-runner] Warning: could not write CODEBASE_RULEBOOK.md: {exc!r}', flush=True)


def _worktree_registered(worktree_list_porcelain: str, path: str) -> bool:
    """Does `git worktree list --porcelain` name EXACTLY this path?

    A line match, not a substring one. Porcelain emits `worktree <path>` with no
    trailing delimiter, and runner worktree paths end in a variable-width job id — so
    `path in stdout` reported /tmp/varic-worktree-7 as registered whenever job 71 was
    live. The cleanup then skipped its rmtree, `git worktree add` failed with "already
    exists", and job 7 failed infra on every retry: the 2026-08-16 wedge, still live
    for every id that prefixes another (reported on PR #451).

    Extracted so the prefix case is testable without a git repo."""
    want = f'worktree {path}'
    return any(ln.strip() == want for ln in (worktree_list_porcelain or '').splitlines())


def _unstage_injected_artifacts(worktree_path: str) -> None:
    """Final guard before push: unstage any runner-injected artifact that reached the
    index (e.g. via `git add -f` or a pre-tracked file the exclude can't cover). Matches
    staged paths against _RUNNER_INJECTED_PATTERNS and `git reset HEAD`s the offenders."""
    res = _git(['-C', worktree_path, 'diff', '--cached', '--name-only'], check=False)
    if res.returncode != 0:
        return
    staged = [p for p in res.stdout.splitlines() if p]
    offenders = []
    for path in staged:
        base = path.rstrip('/').split('/')[-1]
        hit = False
        for pat in _RUNNER_INJECTED_PATTERNS:
            pat_clean = pat.rstrip('/')
            # A '/'-prefixed pattern is ROOT-ANCHORED — the same meaning gitignore gives it,
            # so ONE token is correct in both consumers of this list. It matches that exact
            # repo-root path and nothing nested. Everything else keeps the historical
            # basename behaviour, which is right for node_modules and the askpass helper.
            if pat_clean.startswith('/'):
                if path == pat_clean[1:]:
                    hit = True
                    break
                continue
            if (
                fnmatch.fnmatch(path, pat_clean)
                or fnmatch.fnmatch(base, pat_clean)
                or path == pat_clean
                or path.startswith(pat_clean + '/')
            ):
                hit = True
                break
        # Materialised env files ride along — they are the user's secrets, copied in by
        # us — but ONLY at the repo root, because that is the only place
        # `_materialise_local_env_files` ever writes them. Matching by BASENAME anywhere
        # in the tree meant a customer's own `config/.env.local`, written by their own
        # code and legitimately staged, was silently `git reset` out of their commit and
        # reported as a "runner-injected artifact". (Found by the review-sweep over
        # PR #451.)
        if not hit and path in _MATERIALISED_ENV_FILES:
            hit = True
        if hit:
            offenders.append(path)
    if offenders:
        print(
            f'[varic-runner] Warning: runner-injected artifact(s) staged before push; '
            f'unstaging to keep them out of the PR: {offenders}',
            flush=True,
        )
        _git(['-C', worktree_path, 'reset', 'HEAD', '--', *offenders], check=False)


def _fetch_credentials(base_url: str, headers: dict) -> dict | None:
    """This project's credentials (GE-NEW-5), derived server-side from the runner token. None
    for none set (404) or an error: the caller uses ambient ones. A 409 is a refusal in words
    (`creds.Refused`): the run is refused, never run on ambient ones. NEVER logs a secret."""
    try:
        r = requests.get(
            f'{base_url}/api/devtools/runner/credentials/', headers=headers, timeout=15
        )
    except requests.RequestException as exc:
        print(
            f'[varic-runner] Could not fetch per-project credentials: {exc} — using ambient.',
            flush=True,
        )
        return None
    if r.status_code == 404:
        print(
            '[varic-runner] No per-project credentials set — using ambient credentials.', flush=True
        )
        return None
    if r.status_code == 409:
        raise _creds.Refused(_creds.detail_of(r))
    if r.status_code != 200:
        print(f'[varic-runner] Credentials fetch HTTP {r.status_code} — using ambient.', flush=True)
        return None
    try:
        creds = r.json()
    except ValueError:
        return None
    _creds.remember(creds)
    have_gh = bool(creds.get('github_token'))
    # Readiness: either an api key (api_key mode) OR a subscription OAuth token
    # (subscription mode) makes Claude reachable. v1 control planes send neither
    # auth_mode nor oauth_token → api_key path, unchanged.
    have_auth = _have_claude_auth(creds)
    auth_mode = creds.get('auth_mode') or 'api_key'
    print(
        f'[varic-runner] Per-project credentials loaded '
        f'(github={"yes" if have_gh else "no"}, auth_mode={auth_mode}, '
        f'claude_auth={"yes" if have_auth else "no"}, '
        f'repo={creds.get("github_repo") or "—"}).',
        flush=True,
    )
    return creds


_creds = _seam_module('creds')
_have_claude_auth = _creds.have_claude_auth
apply_claude_auth = _creds.apply_claude_auth
openai_key_from = _creds.openai_key_from
provider_key_from = _creds.provider_key_from
codex_auth_from = _creds.codex_auth_from


def runtime_for(model: str = None):
    """Which CLI runs this model. Resolution lives in the catalog (`dialect_for`),
    never in a call site — that is the D7 invariant: adding a model must not mean
    touching anything outside the catalog. An id the catalog has no vendor for is
    refused (`UnknownModel`), never run as Claude."""
    return _runtime_seam.get_runtime(_known_dialect(model))


def stream_reader_for(model):
    """The runtime whose stream shape a FINISHED run printed. Reading spends nothing, and a
    run only ever started on a known id (`run_model` refuses the rest), so a reader handed
    none or an unknown one reads the claude shape."""
    return _runtime_seam.get_runtime(_catalog.dialect_for(model))


def _known_dialect(model) -> str:
    if not _catalog.provider_for(model):
        raise UnknownModel(
            f'{model!r} is not a model Varic knows — choose one in Settings → AI. '
            'No other model is run in its place.'
        )
    return _catalog.dialect_for(model)


# Sentinel: "caller said nothing", so the ADAPTER's own default wins. Passing
# output=None explicitly is not the same as omitting it — runtime_claude defaults
# to 'stream-json' and a literal None silently drops --output-format, which would
# leave every run reporting zero cost and zero turns instead of failing loudly.
_UNSET = object()

# Kwargs a runtime may legitimately not accept. `effort` reaches claude
# (--effort) and codex (model_reasoning_effort); pi has none and drops it here. Anything OUTSIDE
# this set that an adapter rejects is seam drift, and must fail loudly rather
# than be silently dropped.
_DIALECT_SPECIFIC_KWARGS = frozenset({'effort'})


# Agent credentials WE inject, per vendor. Handing vendor A's key to vendor B's CLI
# is the leak invariant 2 forbids, and full_tools makes it reachable: the agent
# loop's env has already had apply_claude_auth() run over it, so a GPT stage in a
# mixed harness would otherwise carry the project's ANTHROPIC_API_KEY straight into
# the codex child. These are the AGENT's credentials — an app that needs a vendor
# key for itself gets it through app_env, not through the coding CLI's environment.
_VENDOR_AGENT_ENV = {
    'claude': ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'CLAUDE_CODE_OAUTH_TOKEN'),
    'codex': ('OPENAI_API_KEY',),
    'endpoint': ('VARIC_ENDPOINT_KEY',),  # the user's own server's key, pi reads it (runtime/pi)
    # Every key a Google client reads from the env. pi's own credential is
    # VARIC_ENDPOINT_KEY (models.json names it), so these are listed for the STRIPPING
    # side only: an ambient GEMINI_API_KEY on the box must reach no child, pi's included
    # -- claude_child_env deliberately does NOT jail on the ambient-auth shape (keychain
    # login dies behind a jailed HOME), so that child inherits the whole machine env.
    'pi': (
        'GOOGLE_GENERATIVE_AI_API_KEY',
        'GEMINI_API_KEY',
        'GOOGLE_API_KEY',
        'GOOGLE_APPLICATION_CREDENTIALS',
    ),
}


# Vendors whose credential travels by FILE, not env. Their own key must be absent
# from the child env too: codex reads $CODEX_HOME/auth.json, and a stray ambient
# OPENAI_API_KEY on a shared runner box would silently outrank the project's.
_FILE_CREDENTIAL_DIALECTS = frozenset({'codex'})


# Dialects whose own vendor's names are stripped too, because their credential never
# travels under them: codex reads a 0600 auth.json; pi reads the key models.json names,
# so a bare GEMINI_API_KEY in the environment is at best ignored and at worst an ambient
# key outranking the project's own.
#
# Deliberately a SEPARATE set from _FILE_CREDENTIAL_DIALECTS even though codex is
# in both. That one also answers a different question at the worker call site
# ("may this agent commit its own work?"), so folding pi into it would flip
# self_commit for every Gemini run as an invisible side effect of a
# credential-hygiene change. Two questions, two sets.
_ENV_KEYLESS_DIALECTS = frozenset({'codex', 'pi'})
#: The env a dialect's credential does travel in when it is another row's: pi on a hosted
#: vendor reads the key models.json names, the same name the endpoint dialect uses.
_OWN_ENV = {'pi': _VENDOR_AGENT_ENV['endpoint']}


def strip_foreign_credentials(env: dict, dialect: str) -> dict:
    """Leave a child env carrying ONLY the credential that vendor reads from the
    env — and nothing at all for a vendor that reads a file or a config blob.
    In place."""
    keep = set(_OWN_ENV.get(dialect, ()))
    if dialect not in _ENV_KEYLESS_DIALECTS:
        keep.update(_VENDOR_AGENT_ENV.get(dialect, ()))
    for names in _VENDOR_AGENT_ENV.values():
        for name in names:
            if name not in keep:
                env.pop(name, None)
    return env


def run_model(
    *,
    prompt=None,
    model=None,
    cwd=None,
    creds=None,
    extra_env=None,
    base_env=None,
    full_tools=False,
    ambient_flag=_UNSET,
    tools=_UNSET,
    output=_UNSET,
    timeout=_UNSET,
    stdin_input=_UNSET,
    system_prompt_append=_UNSET,
    skip_permissions=_UNSET,
    effort=_UNSET,
    stream=_UNSET,
):
    """Run one stage on whichever CLI owns `model`, in a throwaway jail.

    ONE place owns the three things that differ per vendor — the runtime, the jail
    shape, and how the credential reaches the child — so a mixed harness (say
    codezilla on Claude, bughunter on GPT) needs no per-stage special-casing.

    Credential isolation is the point: a Claude stage never sees OPENAI_API_KEY and
    a Codex stage never sees ANTHROPIC_API_KEY, because each env is built from
    EMPTY and only its own vendor's secret is placed in it. Codex additionally
    takes its key via a 0600 auth.json inside the jail, never the env at all.

    full_tools=True is the AGENT-LOOP shape and it is not optional cosmetics: that
    child runs git/npm inside the worktree and needs the REAL HOME (gitconfig,
    safe.directory), so HOME is left alone — see claude_child_env's docstring,
    which explicitly excludes the worker. Ambient-config suppression is still
    carried, by the --bare/--safe-mode flag for Claude and by a jailed CODEX_HOME
    for Codex. Jailing HOME here would break every `git commit` the agent makes.

    base_env lets a caller pass an env it already assembled (the agent loop injects
    DEVTOOLS_URL / VARIC_RUNNER_TOKEN); extra_env still layers on top of it."""
    dialect = _known_dialect(model)
    rt = _runtime_seam.get_runtime(dialect)
    # E1 — THE DECLARATION IS THE CONTRACT, ASKED HERE.
    #
    # `tools` is the one argument whose silent loss is a SECURITY change rather than
    # a cosmetic one: a stage documented read-only (premap, the 900s rulebook scan)
    # that reaches a runtime which ignores the allowlist runs with full write + shell
    # against the user's own checkout. That is exactly what happened on a former
    # adapter, whose profile declared 'tool-restriction' for weeks before it implemented one.
    # Asking the profile HERE — before any child is spawned, on every dialect — turns
    # the next such divergence into a refusal at dispatch instead of a quiet downgrade.
    if tools is not _UNSET:
        _runtime_seam.require_capability(
            rt.profile, 'tool-restriction', request=f'the tools={tools!r} restriction'
        )
    # R435: under a box the "keys" are job tokens good only at Varic's LLM proxy, so a CLI
    # that cannot be pointed there must be refused now — for the vendor THIS stage spends.
    proxied = _creds.proxy_env(creds)
    if _creds.under_proxy(creds, _catalog.provider_for(model)):
        _runtime_seam.require_capability(
            rt.profile, 'llm-proxy', request="a box job's model calls through Varic"
        )
    source = {**(os.environ if base_env is None else base_env), **(extra_env or {}), **proxied}
    jail = tempfile.mkdtemp(prefix=f'varic-{dialect}-jail-')
    try:
        if dialect == 'codex':
            # Same refusal as the other branches: never an unauthenticated CLI spawn.
            # This matters most on the cross-vendor builtins, where review stages
            # are ADVISORY (an exception returns no findings) — without this
            # preflight "Claude writes, ChatGPT reviews" shipped unreviewed with
            # only a log line when the OpenAI key was missing.
            if not (openai_key_from(creds) or codex_auth_from(creds)) and not allow_ambient():
                raise NoProjectCredential(
                    f'this project has no OpenAI credential — {model} runs on '
                    f"the codex CLI, which needs the project's own OpenAI API "
                    f"key or ChatGPT sign-in. Connect one in the project's "
                    f"settings; no other vendor's key will be substituted."
                )
            if full_tools:
                # Real HOME for git/npm; ambient codex config is still cut because
                # CODEX_HOME points into the throwaway jail.
                env = {
                    **source,
                    'CODEX_HOME': os.path.join(jail, 'codex-home'),
                    'NO_COLOR': '1',
                    'TERM': 'dumb',
                }
            else:
                env = _rt_codex.codex_child_env(source, jail)
            # Key lands in the jailed CODEX_HOME as auth.json (0600), which is
            # where the tool actually reads it from.
            _rt_codex.prepare_codex_home(
                jail,
                openai_api_key=openai_key_from(creds),  # cloud
                auth_json=codex_auth_from(creds),  # desktop subscription
                base_url=proxied.get('OPENAI_BASE_URL', ''),
            )
            ambient = None  # claude-dialect arg; codex has no equivalent
        elif dialect == 'pi':
            # A hosted vendor's model on pi (Gemini): the project's own key for the model's
            # own catalog row, at the vendor -- or at Varic's relay under a box, its job token.
            provider = _catalog.provider_for(model)
            key = provider_key_from(creds, provider)
            if not key:
                raise NoProjectCredential(
                    f'this project has no {provider} credential — {model} runs on the pi '
                    f"CLI, which needs that vendor's API key. Connect it in the project's "
                    f"settings; no other vendor's key will be substituted."
                )
            relay = ((creds or {}).get('llm_base_urls') or {}).get(provider)
            server = {'base_url': relay or _rt_pi.GOOGLE_BASE_URL, 'token': key, 'wire': provider}
            env = _rt_pi.child_env(source, jail, server, model, full_tools=full_tools)
            # pi reads AGENTS.md and works where it starts: never the runner's own checkout.
            cwd = cwd or jail
            ambient = None
        elif dialect == 'endpoint':
            # The project's own server, on pi: the address and key come from the claim's
            # credentials (`endpoint`), never from the machine, and nothing else stands in.
            server = _rt_pi.server_from(creds)
            if not server:
                raise NoProjectCredential(
                    f'this project has no server connected for {model} — connect it under '
                    "Models; no other vendor's model is run in its place."
                )
            env = _rt_pi.child_env(source, jail, server, model, full_tools=full_tools)
            # pi reads AGENTS.md and works where it starts: never the runner's own checkout.
            cwd = cwd or jail
            ambient = None
        else:
            # The refusal must hold on EVERY claude path, full_tools included: the
            # credential question is orthogonal to the HOME jail. Without this,
            # only the jailed fast path refused — the agent loop (full_tools) and
            # every review/scan stage silently borrowed the machine's own login
            # for a zero-credential project.
            if (
                not (source.get('ANTHROPIC_API_KEY') or source.get('CLAUDE_CODE_OAUTH_TOKEN'))
                and not allow_ambient()
            ):
                raise NoProjectCredential(NO_CLAUDE_CREDENTIAL_MSG)
            env = dict(source) if full_tools else claude_child_env(source, jail)
            # _UNSET means the CALLER said nothing → send no flag, exactly as the
            # adapter default does. Computing bare_mode_flag() here instead would
            # silently add --bare/--safe-mode to every stage that omits it, which
            # disables the repo's CLAUDE.md, hooks, MCP and skills. Suppression is
            # opt-in (BARE_WORKER) and the callers that want it pass it explicitly.
            ambient = None if ambient_flag is _UNSET else ambient_flag

        # Belt and braces: whatever branch built `env`, it must not carry another
        # vendor's agent credential. Cheap, and the only defence on the full_tools
        # path where the caller's env is passed through wholesale.
        strip_foreign_credentials(env, dialect)

        call = {'prompt': prompt, 'model': model, 'cwd': cwd, 'env': env}
        if ambient is not None:
            call['ambient_flag'] = ambient
        for name, value in (
            ('tools', tools),
            ('output', output),
            ('timeout', timeout),
            ('stdin_input', stdin_input),
            ('effort', effort),
            ('system_prompt_append', system_prompt_append),
            ('skip_permissions', skip_permissions),
            ('stream', stream),
        ):
            if value is not _UNSET:
                call[name] = value

        sig = inspect.signature(rt.run)
        # A runtime that declares **kwargs accepts anything — nothing to filter.
        if any(prm.kind is inspect.Parameter.VAR_KEYWORD for prm in sig.parameters.values()):
            return rt.run(**call)
        accepted = sig.parameters
        for name in [k for k in call if k not in accepted]:
            if name not in _DIALECT_SPECIFIC_KWARGS:
                raise TypeError(
                    f'{dialect} runtime cannot accept {name!r} — the seam signature '
                    f'has drifted; fix the adapter rather than dropping the argument'
                )
            call.pop(name)
        return rt.run(**call)
    finally:
        shutil.rmtree(jail, ignore_errors=True)


# Env vars a jailed `claude` child may inherit — everything else is cut. Shape ported
# from yc-software/qm src/harness/claude-harness.ts (MIT): the jail makes ambient-config
# leaks structural rather than case-by-case (a poisoned ~/.claude.json or a stray
# operator-shell ANTHROPIC_* var can no longer reach the child unless listed here).
CLAUDE_ENV_PASSTHROUGH = (
    'PATH',
    'TMPDIR',
    'LANG',
    'LC_ALL',
    'SSL_CERT_FILE',
    'SSL_CERT_DIR',
    'NODE_EXTRA_CA_CERTS',
    'HTTP_PROXY',
    'HTTPS_PROXY',
    'NO_PROXY',
    'ALL_PROXY',
    'ANTHROPIC_API_KEY',
    'ANTHROPIC_AUTH_TOKEN',
    'ANTHROPIC_BASE_URL',
    'CLAUDE_CODE_OAUTH_TOKEN',
)


def bare_mode_flag(env: dict) -> str:
    """The ambient-config-suppression flag for a one-shot `claude` call, decided off
    the EFFECTIVE child env (what the process will actually see), not off creds —
    the two fast-path call sites don't carry creds, and env-derivation also mirrors
    claude's own precedence (an API key wins when both credentials are set).

    `--bare` never reads OAuth or keychain credentials (its own --help states it;
    verified 2.1.185 — MULTI_RUNTIME_HARNESS_PLAN.md §8), so it is only safe when an
    API key is present. `--safe-mode` suppresses the same ambient config (CLAUDE.md /
    skills / plugins / hooks / MCP) but leaves auth working — the right choice under
    subscription-token or ambient-keychain auth."""
    return '--bare' if env.get('ANTHROPIC_API_KEY') else '--safe-mode'


class NoProjectCredential(RuntimeError):
    """The project has no credential for the provider its model belongs to.

    A refusal, deliberately — never a fallback. Borrowing the machine's login makes
    a broken project look healthy on the developer's laptop and fail confusingly on
    the customer's."""


class UnknownModel(NoProjectCredential):
    """The model id names no vendor the catalog knows: a refusal, like a missing key."""


NO_CLAUDE_CREDENTIAL_MSG = (
    'no Claude credential for this project — connect one in the project, '
    "or set VARIC_ALLOW_AMBIENT_AUTH=1 to use this machine's own login "
    '(development only)'
)


def allow_ambient() -> bool:
    """Dev-only escape hatch for the machine's own CLI login. Off unless asked."""
    return (_runner_env('ALLOW_AMBIENT_AUTH', '') or '').strip() in ('1', 'true', 'yes')


def claude_child_env(source: dict, jail: str) -> dict:
    """Child env for a no-tools one-shot `claude` call (the fast path).

    Two shapes, decided by whether an EXPLICIT credential rides the env:

    - explicit (ANTHROPIC_API_KEY or CLAUDE_CODE_OAUTH_TOKEN present — every cloud
      and sealed-key local path): built from EMPTY. HOME and CLAUDE_CONFIG_DIR point
      inside `jail` (a throwaway dir the caller creates and removes), so
      ~/.claude.json and ~/.claude/ simply don't exist for the child; only
      CLAUDE_ENV_PASSTHROUGH vars are inherited, and auth rides the passthrough.

    - ambient (neither var — a dev machine logged in via keychain): NO jail.
      VERIFIED 2026-08-05 on claude 2.1.185: keychain auth does not survive a
      jailed HOME (`--safe-mode` + jail → "Not logged in", duration_api_ms 0;
      `--safe-mode` + real HOME → PONG in 2960ms). The ambient-config cut is
      carried by the FLAG alone, which the same smoke proved sufficient: a
      poisoned CLAUDE.md in cwd did not leak under --safe-mode with real HOME.

    NOT used for the full-tool agent worker: that child runs git/npm in the worktree
    and needs the real HOME (gitconfig, safe.directory) — its ambient-config cut is
    the --bare/--safe-mode flag, and its env jail lands with the runtime seam
    (QM_SLICE_1_RUNTIME_SEAM.md), not here."""
    explicit = bool(source.get('ANTHROPIC_API_KEY') or source.get('CLAUDE_CODE_OAUTH_TOKEN'))
    if not explicit:
        # AMBIENT: no credential of our own, so the child would fall through to
        # whatever this MACHINE is logged into. That is how a project with zero
        # credentials silently ran on the developer's personal Claude session —
        # no error, no notice, and on a customer's machine it would fail for the
        # first time in production instead.
        #
        # A project's run uses THAT PROJECT's credential or it does not run. The
        # keychain path still exists because a jailed HOME genuinely kills keychain
        # auth (verified 2026-08-05), but it is now something you ask for.
        if not allow_ambient():
            raise NoProjectCredential(NO_CLAUDE_CREDENTIAL_MSG)
        return {**source, 'NO_COLOR': '1', 'TERM': 'dumb'}
    env = {
        'HOME': jail,
        'CLAUDE_CONFIG_DIR': os.path.join(jail, '.claude'),
        'NO_COLOR': '1',
        'TERM': 'dumb',
    }
    for name in CLAUDE_ENV_PASSTHROUGH:
        if source.get(name) is not None:
            env[name] = source[name]
    return env


def _fetch_rulebook(base_url: str, headers: dict) -> tuple[str, dict | None]:
    """Fetch the project's rendered CODEBASE_RULEBOOK.md export AND its structured
    responsive_profile. Project is derived server-side from the runner token. Returns
    (export_text, responsive_profile|None) — ('', None) on any error or when no rulebook
    exists — NEVER crashes the run (render-nothing / gate-off fallback)."""
    try:
        r = requests.get(f'{base_url}/api/devtools/runner/rulebook/', headers=headers, timeout=15)
    except requests.RequestException as exc:
        print(f'[varic-runner] Could not fetch rulebook: {exc} — skipping injection.', flush=True)
        return '', None
    if r.status_code != 200:
        print(
            f'[varic-runner] Rulebook fetch HTTP {r.status_code} — skipping injection.', flush=True
        )
        return '', None
    try:
        data = r.json()
    except ValueError:
        return '', None
    export = data.get('export') or ''
    profile = (
        data.get('responsive_profile') if isinstance(data.get('responsive_profile'), dict) else None
    )
    if export:
        print(
            f'[varic-runner] Rulebook loaded ({len(export)} bytes, state={data.get("scan_state")}).',
            flush=True,
        )
    return export, profile


def _write_askpass_script(dir_path: str) -> str:
    """Write a GIT_ASKPASS helper that supplies a GitHub token over HTTPS WITHOUT
    putting the token in the remote URL (so it never lands in logs/reflog). The token
    is passed to git via the VARIC_GIT_TOKEN env var, read by this script at prompt time."""
    path = os.path.join(dir_path, '.varic-askpass.sh')
    with open(path, 'w') as f:
        f.write(
            '#!/bin/sh\n'
            '# git calls this for both "Username for ..." and "Password for ..." prompts.\n'
            'case "$1" in\n'
            '  Username*) echo "x-access-token" ;;\n'
            '  *) echo "$VARIC_GIT_TOKEN" ;;\n'
            'esac\n'
        )
    os.chmod(path, 0o700)
    return path


def _repo_path(github_repo: str) -> str:
    """Normalize 'owner/name', an https URL, or a git@ URL → 'owner/name'."""
    s = github_repo.strip().removesuffix('.git')
    if 'github.com' in s:
        s = s.split('github.com', 1)[1].lstrip('/:')
    return s.strip('/')


def _repo_slug(github_repo: str) -> str:
    """'owner/name' (or a URL) → a filesystem-safe 'owner-name' slug for the clone dir."""
    return _repo_path(github_repo).replace('/', '-') or 'project'


def _ensure_project_clone(github_repo: str, github_token: str, default_branch: str) -> str | None:
    """Clone (or fast-forward) THIS project's repo into REPOS_DIR/<slug> using the
    project's own GitHub token over HTTPS (via GIT_ASKPASS — no token in the URL).
    Returns the clone path, or None on failure. Epic B (RP-2)."""
    if not github_repo:
        print(
            '[varic-runner] PER_PROJECT_REPO=1 but project has no github_repo — cannot clone.',
            flush=True,
        )
        return None
    clone_dir = os.path.join(REPOS_DIR, _repo_slug(github_repo))
    os.makedirs(REPOS_DIR, exist_ok=True)

    askpass = _write_askpass_script(REPOS_DIR)
    git_env = {
        **os.environ,
        'GIT_ASKPASS': askpass,
        'VARIC_GIT_TOKEN': github_token or '',
        'GIT_TERMINAL_PROMPT': '0',
    }
    https_url = f'https://github.com/{_repo_path(github_repo)}.git'

    def _run(args, cwd=None):
        return subprocess.run(['git', *args], cwd=cwd, env=git_env, capture_output=True, text=True)

    try:
        if not os.path.isdir(os.path.join(clone_dir, '.git')):
            print(f'[varic-runner] Cloning {github_repo} → {clone_dir} ...', flush=True)
            r = _run(['clone', '--branch', default_branch, https_url, clone_dir])
            if r.returncode != 0:
                # branch may not exist yet; retry without --branch
                r = _run(['clone', https_url, clone_dir])
            if r.returncode != 0:
                print(f'[varic-runner] Clone failed: {r.stderr.strip()}', flush=True)
                return None
        else:
            print(f'[varic-runner] Updating existing clone {clone_dir} ...', flush=True)
            _run(['fetch', 'origin', default_branch], cwd=clone_dir)
            _run(['checkout', default_branch], cwd=clone_dir)
            _run(['merge', '--ff-only', f'origin/{default_branch}'], cwd=clone_dir)
        # Make the clone safe for the runner user (mirrors RUNNER_SETUP hardening).
        # Check-before-add so repeated runs don't accumulate duplicate global entries.
        existing = subprocess.run(
            ['git', 'config', '--global', '--get-all', 'safe.directory'],
            capture_output=True,
            text=True,
        ).stdout.split('\n')
        if clone_dir not in existing:
            subprocess.run(
                ['git', 'config', '--global', '--add', 'safe.directory', clone_dir],
                capture_output=True,
                text=True,
            )
        return clone_dir
    finally:
        try:
            os.remove(askpass)
        except OSError:
            pass


def _current_branch() -> str:
    result = _git(['branch', '--show-current'], check=False)
    return result.stdout.strip() or 'main'


def _branch_commit_count(base: str, branch: str) -> int:
    """Commits on `branch` not reachable from `base` — i.e. work this run produced."""
    result = _git(['rev-list', '--count', f'{base}..{branch}'], check=False)
    if result.returncode != 0:
        return 0
    try:
        return int(result.stdout.strip())
    except ValueError:
        return 0


# Per-project DB identity (Epic B). A per-project runner instance sets these in its
# env so its run-DB clones/template never collide with another project's; defaults
# preserve the legacy single-project (varic) names.
DB_USER = _runner_env('DB_USER', 'varic')
DB_LIVE = _runner_env('DB_LIVE', 'varic')
DB_TEMPLATE = _runner_env('DB_TEMPLATE', 'varic_template')

# Per-project repo independence (Epic B). When PER_PROJECT_REPO=1, the runner clones
# THIS project's own repo (resolved from its token) into REPOS_DIR/<slug> and operates
# there, instead of the single shared checkout.
# DEFAULT-ON (M1): per-project is now the standard mode. On the next runner restart a
# project's runner operates on a clone of its own github_repo (REPOS_DIR/<slug>) instead
# of the shared /opt/varic checkout. Prod can pin VARIC_PER_PROJECT_REPO=0 to opt out
# during cutover.
PER_PROJECT_REPO = _runner_env('PER_PROJECT_REPO', '1')
REPOS_DIR = _runner_env('REPOS_DIR', '/opt/repos')

# varic per-run Postgres clone. When VARIC_RUN_DB=0 the runner skips the per-run
# Postgres template/clone entirely (for non-varic repos / local mode). Default '1'
# preserves current varic prod behaviour.
RUN_DB = _runner_env('RUN_DB', '1')

# Local execution mode (M1). When VARIC_LOCAL_REPO is an absolute path the runner
# operates that existing local clone in place — no clone, no fetch, no push, no PR;
# it leaves a local branch and a creds-less run is a SUCCESS. '' = off. The local
# predicate is bool(LOCAL_REPO); behaviour is driven by this flag, never by base_url.
LOCAL_REPO = _runner_env('LOCAL_REPO', '')  # VARIC_LOCAL_REPO=<abs path>; '' = off


def _psql(sql: str, db: str = 'postgres') -> subprocess.CompletedProcess:
    """Run a SQL statement against Postgres via docker-compose exec db psql."""
    return subprocess.run(
        ['docker-compose', 'exec', '-T', 'db', 'psql', '-U', DB_USER, '-d', db, '-c', sql],
        capture_output=True,
        text=True,
        check=False,
    )


def _ensure_template_db() -> bool:
    """Create the template DB if it doesn't exist. Returns True on success."""
    result = _psql(f"SELECT 1 FROM pg_database WHERE datname = '{DB_TEMPLATE}';")
    if '1 row' not in result.stdout:
        # Create template from the current live DB (schema clone)
        r = _psql(
            f'CREATE DATABASE {DB_TEMPLATE} TEMPLATE {DB_LIVE};',
        )
        if r.returncode != 0:
            print(f'[varic-runner] Warning: could not create {DB_TEMPLATE}: {r.stderr.strip()}')
            return False
        print(f'[varic-runner] Created {DB_TEMPLATE} database.')
    return True


def _create_run_db(run_id: int) -> str | None:
    """Clone the template DB into run_{id}. Returns the DB name or None on failure."""
    db_name = f'run_{run_id}'
    r = _psql(f'CREATE DATABASE {db_name} TEMPLATE {DB_TEMPLATE};')
    if r.returncode != 0:
        print(f'[varic-runner] Warning: could not create run DB {db_name}: {r.stderr.strip()}')
        return None
    print(f'[varic-runner] Created run DB: {db_name}')
    return db_name


def _drop_run_db(run_id: int) -> None:
    """Drop the run_{id} database."""
    db_name = f'run_{run_id}'
    # Terminate any connections first
    _psql(
        f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{db_name}';",
    )
    r = _psql(f'DROP DATABASE IF EXISTS {db_name};')
    if r.returncode != 0:
        print(f'[varic-runner] Warning: could not drop run DB {db_name}: {r.stderr.strip()}')
    else:
        print(f'[varic-runner] Dropped run DB: {db_name}')


def _refresh_template_db() -> None:
    """Re-migrate the template DB so it tracks the repo's current migration state."""
    r = subprocess.run(
        [
            'docker-compose',
            'exec',
            '-T',
            '-e',
            f'POSTGRES_DB={DB_TEMPLATE}',
            'backend',
            'python',
            'manage.py',
            'migrate',
            '--database=default',
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if r.returncode != 0:
        print(f'[varic-runner] Warning: template refresh failed: {r.stderr.strip()}')
    else:
        print(f'[varic-runner] {DB_TEMPLATE} refreshed.')


# ─── Python-dispatch orchestrator ────────────────────────────────────────────


@dataclasses.dataclass
class WorkerResult:
    ticket: dict
    status: str  # 'IMPLEMENTED' | 'BLOCKED' | nochange.STATUS
    files: list[str]
    notes: str
    metrics: dict = dataclasses.field(default_factory=dict)  # cost/turns/tokens/route
    # Structured failure reason (honest workflow status). kind ∈ 'infra'|'agent'|''.
    # 'infra' = the CLI/environment failed (bad key, overloaded, missing binary) — the
    # agent never really ran; 'agent' = the agent ran and produced no changes.
    error_kind: str = ''
    error_message: str = ''


@dataclasses.dataclass
class BatchResult:
    done: list[str]  # ticket IDs successfully implemented
    blocked: list[str]  # ticket IDs that could not be implemented
    logs: dict[str, str] = dataclasses.field(
        default_factory=dict
    )  # ticket id -> captured transcript
    recalled: dict[str, list] = dataclasses.field(
        default_factory=dict
    )  # ticket id -> recalled lesson ids (provenance)
    errors: dict[str, tuple] = dataclasses.field(
        default_factory=dict
    )  # ticket id -> (error_kind, error_message)
    files: dict[str, list[str]] = dataclasses.field(
        default_factory=dict
    )  # ticket id -> touched paths (domain_tag input)
    review_notes: dict = dataclasses.field(default_factory=dict)  # tid -> why not reviewed


# ─── Observability: per-ticket cost/token metrics → JSONL (deterministic, no AI) ─

# Per-ticket-run history: append-only JSONL, flock-guarded so parallel tickets never overlap
# (`python runner/ticket_costs.py` reads it). VARIC_METRICS_FILE moves it off a box's
# root-owned install dir (`host_agent/runner_child.py`).
METRICS_FILE = os.environ.get('VARIC_METRICS_FILE') or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'metrics', 'ticket_costs.jsonl'
)

# Repo root = parent of runner/. Used to reuse the main checkout's frontend/node_modules
# (never committed) for the real build check inside ephemeral worktrees.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# Moved verbatim behind the runtime seam (Slice 1) — aliases keep every existing
# import and test target working. See runner/runtime/claude.py.
_extract_run_metrics = _rt_claude.extract_run_metrics
_classify_result_event = _rt_claude.classify_result_event
_classify_worker_result_event = _rt_claude.classify_worker_result_event


def _classify_stream_failure(lines, model=None):
    """Dialect-aware CLI-failure classification → (error_kind, error_message).

    The Claude classifier reads the stream-json terminal result event; a codex
    stream carries `turn.failed` (and plain-text CLI notices) instead, so a dead
    OpenAI key was classified 'agent'/'no changes produced' — honest-status broken
    for the runtime the gates now expose, and the retry ladder's infra fail-fast
    never fired (a dead key burned a re-roll plus a forced fast path).

    Classification reads ONLY the turn.failed message and non-JSONL notice lines —
    never item payloads, which embed repo content (a repo that mentions "billing"
    or "403" must not read as an expired credential)."""
    # ASK THE RUNTIME, never the id: each adapter reads its own stream shape (D7). A stuck
    # answer (a loop, raw control tokens, the prompt's `<reason>`) is the model, not the
    # ticket: fail fast, a re-roll on the same model loops again.
    reader = stream_reader_for(model)
    kind, why = reader.classify_stream_failure(lines)
    stuck = '' if kind else _degenerate.answer_failure(reader.assistant_text(lines))
    return ('infra', stuck) if stuck else (kind, why)


def _redact_secrets(text: str) -> str:
    """Scrub credential material from text that ships upstream (error_message / delivery
    notes): git/gh stderr can echo a CUSTOMER repo's own remotes (https://user:token@…), and
    a CLI can echo the key it was handed. Defense in depth (`creds.redact`)."""
    return _creds.redact(text)


def _write_metric(record: dict) -> None:
    """Append one ticket-run record to the JSONL, flock-guarded so concurrent
    (parallel) ticket writes never interleave. Best-effort — never breaks a run."""
    try:
        os.makedirs(os.path.dirname(METRICS_FILE), exist_ok=True)
        line = json.dumps(record, separators=(',', ':'))
        with open(METRICS_FILE, 'a') as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                f.write(line + '\n')
                f.flush()
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)
    except OSError as e:
        print(
            f'[varic-runner] Warning: could not write metric for {record.get("ticket")}: {e}',
            flush=True,
        )


def _fetch_tickets(base_url: str, headers: dict) -> dict[str, dict]:
    """Return {ticket_id: ticket_dict} for all runner-visible tickets."""
    r = requests.get(f'{base_url}/api/devtools/runner/tickets/', headers=headers, timeout=20)
    r.raise_for_status()
    return {str(t['id']): t for t in r.json()}


def _group(ticket_ids: list[str], tickets: dict[str, dict]) -> list[list[str]]:
    """Group tickets into chains. Different agents → parallel; same agent → sequential."""
    by_agent: defaultdict[str, list[str]] = defaultdict(list)
    for tid in ticket_ids:
        agent = tickets.get(tid, {}).get('agent') or tid
        by_agent[agent].append(tid)
    for ids in by_agent.values():
        ids.sort()
    return list(by_agent.values())


_PACK_EXCLUDES = [
    '!**/node_modules/**',
    '!**/.git/**',
    '!**/migrations/**',
    '!**/dist/**',
    '!**/build/**',
    '!**/*.lock',
    '!**/package-lock.json',
    '!**/*.md',
    '!**/.claude/**',
]  # the pack points at CODE, not docs/agent files


def _relevant_files(ticket: dict, cwd: str, top: int = 6) -> list[tuple[str, list[int]]]:
    """Grep high-signal terms from the ticket and return ranked (path, matched_lines)
    for the most relevant CODE files. Shared by the context pack (hint) and the
    fast-path (which reads the file contents). Empty list if nothing useful found.
    """
    raw = ticket.get('raw_markdown', '') or ''
    if not raw.strip():
        return []

    terms: set[str] = set()
    terms.update(re.findall(r'[\w/.-]+\.(?:tsx?|py|json)', raw))  # file names
    terms.update(re.findall(r'\b[A-Z][a-z]+(?:[A-Z][a-z0-9]+)+\b', raw))  # PascalCase
    for span in re.findall(r'`([^`]+)`', raw):  # backtick code
        for tok in re.findall(r'[A-Za-z_][A-Za-z0-9_./-]{3,}', span):
            terms.add(tok)
    stop = {
        'this',
        'that',
        'with',
        'from',
        'into',
        'when',
        'each',
        'should',
        'their',
        'function',
        'component',
        'endpoint',
        'returns',
        'string',
        'number',
        'value',
        'true',
        'false',
        'null',
        'none',
    }
    terms = {t for t in terms if len(t) >= 4 and t.lower() not in stop}
    if not terms:
        return []

    if shutil.which('rg'):
        cmd = ['rg', '-n', '-F', '--max-count', '20']
        for g in _PACK_EXCLUDES:
            cmd += ['-g', g]
        for t in sorted(terms):
            cmd += ['-e', t]
    else:
        cmd = ['grep', '-rnF']
        for t in sorted(terms):
            cmd += ['-e', t]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd, timeout=20)
    except (subprocess.TimeoutExpired, OSError):
        return []

    file_lines: dict[str, list[int]] = defaultdict(list)
    for line in r.stdout.splitlines():
        parts = line.split(':', 2)
        if len(parts) < 3:
            continue
        path, lineno = parts[0], parts[1]
        if not lineno.isdigit():
            continue
        if path.endswith('.md') or any(
            seg in path for seg in ('node_modules/', '.git/', '/migrations/', '/dist/', '.claude/')
        ):
            continue
        file_lines[path].append(int(lineno))

    if not file_lines:
        return []

    path_terms = [t.lstrip('./') for t in terms if re.search(r'\.(?:tsx?|py|json)$', t)]

    def _score(item):
        path, lines = item
        named = any(path.lstrip('./').endswith(t) for t in path_terms)
        return (1000 if named else 0) + len(set(lines))

    return [
        (p, sorted(set(ls))) for p, ls in sorted(file_lines.items(), key=_score, reverse=True)[:top]
    ]


def _context_pack(ticket: dict, cwd: str) -> str:
    """Additive 'start here' file map for the agent-loop worker (a hint, not a limit)."""
    ranked = _relevant_files(ticket, cwd)
    if not ranked:
        return ''
    rows = []
    for path, lines in ranked:
        shown = ', '.join(str(n) for n in lines[:12])
        more = f' (+{len(lines) - 12} more)' if len(lines) > 12 else ''
        rows.append(f'  - {path}  — matched at lines {shown}{more}')
    return (
        "START HERE — files in this worktree that mention the ticket's terms "
        '(a hint, not a limit — read the specific sections you need, and read other '
        'files if the ticket requires it):\n' + '\n'.join(rows) + '\n\n'
    )


def _worker_prompt(
    ticket: dict,
    agent_ctx: str,
    context_pack: str = '',
    lessons: str = '',
    packs: str = '',
    self_commit: bool = True,
    knowledge: str = '',
    plan: str = '',
) -> str:
    tid = ticket['id']
    agent = ticket.get('agent', 'domain expert')
    raw = ticket.get('raw_markdown', '')
    lessons_block = (
        (
            'RELEVANT PAST LESSONS (learned on THIS project — honor them; do not repeat these mistakes):\n'
            f'{lessons}\n\n'
        )
        if lessons
        else ''
    )
    packs_block = f'{packs}\n\n' if packs else ''
    # Verticals are deleted, so nothing populates agent_ctx on the production paths
    # today — render the header only when a caller actually supplies context, never as
    # an empty section.
    domain_block = f'YOUR DOMAIN CONTEXT:\n{agent_ctx}\n\n' if agent_ctx else ''
    # Product intent (PR 3): the control plane renders the project's blessed KB into the
    # claim as `knowledge_block` and the runner injects it VERBATIM — the block already
    # carries its own '## Product intent (maintainer-blessed)' heading (knowledge_core.HEADER),
    # so wrapping it in another header (the agent_ctx slot's 'YOUR DOMAIN CONTEXT:') would
    # double-head it. Absent field → '' → byte-identical prompt to before.
    knowledge_block = f'{knowledge}\n\n' if knowledge else ''
    # The approved plan (CHAT_MODES_V1_PLAN §7): when this ticket was created by pressing
    # Build on a plan, the control plane renders the bytes a human APPROVED into the claim
    # as `plan_block` and the runner injects them VERBATIM — same contract as knowledge,
    # same reason: the runner stays dumb, never fetches a plan, never re-derives one. The
    # block carries its own '## The approved plan' heading, so it must not be re-wrapped.
    # Absent field (ordinary ticket, older control plane, failed provenance check) -> ''
    # -> byte-identical prompt to before.
    plan_block = f'{plan}\n\n' if plan else ''
    # §7 screenshot rail: '' for non-envelope tickets and image-blind harnesses.
    marks_block = _mark_assets_mod.prompt_block(tid)
    marks_block = f'{marks_block}\n\n' if marks_block else ''
    return (
        # Order is deliberate: role framing, then product intent, then the ticket. Intent
        # is standing background about what the product IS, not a task: it must be held
        # while reading the ticket, so it lands before TICKET: and never competes with it
        # for "what am I doing". (An approved-preview brief used to sit above all of it.)
        f'You are the {agent} domain expert implementing ticket {tid}. You are running headless.\n'
        'Your working directory IS an isolated git worktree already based on the correct branch.\n\n'
        f'{knowledge_block}'
        f'TICKET:\n{raw}\n\n'
        f'{marks_block}'
        # AFTER the ticket, deliberately. The plan is why this ticket exists, not what to
        # do — a human approved the TICKET as the scoped unit of work, and putting the whole
        # plan above it would invite the worker to implement all of it.
        f'{plan_block}'
        f'{domain_block}'
        f'{packs_block}'
        f'{context_pack}'
        f'{lessons_block}'
        'RULES:\n'
        # "If it does not exist" is load-bearing: the runner lays the rulebook export
        # down only for projects that HAVE one, so on a rulebook-less project the old
        # unconditional wording pointed at a file that was never there. Claude
        # shrugged and proceeded; codex — obeying the instruction more literally —
        # searched for it, failed, and reported BLOCKED ("required rules could not
        # be read") on tickets it could complete. Caught live by the D12 sweep:
        # 2 of 2 codex cases blocked on a bare clone before any code was touched.
        '1. Read CODEBASE_RULEBOOK.md before writing any code. If the file does not\n'
        '   exist, this project has no rulebook — proceed without it; its absence is\n'
        '   normal and NEVER a reason to report BLOCKED.\n'
        '2. Implement ONLY what the ticket requires. Do not touch unrelated files.\n'
        '3. Work fast and surgically — EVERY tool call re-reads your whole context and costs money:\n'
        '   a. Locate code with grep/glob FIRST, then Read only the specific lines you need via\n'
        '      offset/limit. NEVER Read a file larger than ~400 lines in full — slice it.\n'
        '   b. Do NOT run build/install/lint/test commands (npm run build, npm install, pytest,\n'
        '      manage.py, docker-compose). A deterministic build gate runs on your work AFTER\n'
        '      this session and its failures come back to you as fixes, so running them here\n'
        '      only burns time and tokens on an answer you will be given.\n'
        '   c. Do NOT investigate git history (git log -S, git log --all, git show, git blame).\n'
        "4. File paths in the ticket may be APPROXIMATE or wrong. If a path doesn't exist,\n"
        '   grep/glob for the file basename or the named function/symbol and use the REAL path.\n'
        "   NEVER report BLOCKED/no-changes for a 'missing' file without first searching for it.\n"
        '5. If the ticket already appears implemented, confirm it in <=2 reads of the CURRENT files\n'
        '   and report NOTHING_TO_CHANGE (below). Do NOT dig through git history to prove it.\n'
        '6. Read back ONLY the specific lines you changed; verify against acceptance criteria.\n'
        # Rule 7 must match what the sandbox ALLOWS. Codex's workspace-write sandbox
        # denies .git writes (index.lock), so ordering it to commit produced honest
        # BLOCKED reports on finished work: "Implemented both labels, but the
        # required commit could not be created". The runner already commits on the
        # worker's behalf for exactly this sandbox (_commit_uncommitted_work), but
        # that path fires only on a marker-claimed IMPLEMENTED — so the prompt and
        # the sandbox must agree, or done work grades as BLOCKED. Caught live by
        # D12 sweep attempt 2, cases 1 and 2.
        + (
            f'7. Commit your work:  git add -A && git commit -m "ticket {tid}: <one-line summary>"\n\n'
            if self_commit
            else '7. Do NOT run git commit — this sandbox cannot write .git. Leave your edits\n'
            '   in the working tree; the runner commits them for you. Report IMPLEMENTED\n'
            '   with the files you changed — an uncommitted tree is NOT a reason to\n'
            '   report BLOCKED.\n\n'
        )
        + 'When done, output EXACTLY this block as the LAST thing you print (machine-parsed):\n'
        '<<<RESULT>>>\n'
        '{"status":"IMPLEMENTED","files":["path",...],"notes":"<short>"}\n'
        '<<<END>>>\n\n' + _nochange.PROMPT + 'If you cannot complete the ticket, output:\n'
        '<<<RESULT>>>\n'
        '{"status":"BLOCKED","files":[],"notes":"<reason>"}\n'
        '<<<END>>>'
    )


def _commit_uncommitted_work(cwd: str, ticket: dict) -> str:
    """Commit a dirty tree on the agent's behalf. Returns the new HEAD, or ''.

    Not every runtime CAN commit. Codex sandboxes the workspace and denies writes to
    .git, so `git commit` fails with "cannot create .git/index.lock" no matter how
    correct the work is — proven on a real ticket, where it wrote the right code and
    the runner then reported "no changes produced" because HEAD had not moved.

    Committing here keeps git state authoritative for everything downstream (the
    branch push and the PR both need a commit) without asking each adapter to fight
    its own sandbox. Respects _protect_worktree: `git commit -a` stages tracked edits
    and any file the worktree's exclude rules already permit."""
    tid = ticket.get('id', 'ticket')
    add = subprocess.run(
        ['git', '-C', cwd, 'add', '-A'], capture_output=True, text=True, check=False
    )
    if add.returncode != 0:
        print(
            f"[varic-runner] {tid}: could not stage the agent's work: {add.stderr.strip()[:160]}",
            flush=True,
        )
        return ''
    title = (ticket.get('title') or ticket.get('what_to_do') or '').strip().splitlines()
    subject = (title[0].lstrip('# ').strip() if title else '') or 'apply agent changes'
    # Fill ONLY a missing identity, exactly as _ensure_repo_has_commit does and for the
    # same reason: `git commit` refuses outright without one, and a fresh desktop clone
    # (or any CI runner) often has none. Without this the commit silently failed, HEAD
    # never moved, and a correct run was reported as "no changes produced" — the precise
    # outcome this function exists to prevent. A configured user still authors their own
    # commit, because a present field is left alone.
    idents: list[str] = []
    for key, fallback in (('user.email', 'runner@varic.ai'), ('user.name', 'varic-runner')):
        have = subprocess.run(
            ['git', '-C', cwd, 'config', key], capture_output=True, text=True, check=False
        )
        if not have.stdout.strip():
            idents += ['-c', f'{key}={fallback}']
    commit = subprocess.run(
        ['git', '-C', cwd, *idents, 'commit', '-m', f'ticket {tid}: {subject}'],
        capture_output=True,
        text=True,
        check=False,
    )
    if commit.returncode != 0:
        print(
            f'[varic-runner] {tid}: commit-on-behalf failed: {commit.stderr.strip()[:160]}',
            flush=True,
        )
        return ''
    print(
        f"[varic-runner] {tid}: committed the agent's uncommitted work "
        f'(its runtime could not write .git).',
        flush=True,
    )
    return subprocess.run(
        ['git', '-C', cwd, 'rev-parse', 'HEAD'], capture_output=True, text=True, check=False
    ).stdout.strip()


def _metrics_for(lines: list[str], model: str = None) -> dict:
    """Usage/cost from the runtime that ACTUALLY ran (`metrics` on every adapter): one parser
    over another's output silently yields cost 0.0 and null tokens."""
    return stream_reader_for(model).metrics(lines, model)


def _parse_worker_result(
    lines: list[str],
    cwd: str,
    ticket: dict,
    base_head: str = '',
) -> WorkerResult:
    """Determine outcome from git state (authoritative) + optional marker JSON (notes only)."""
    payload = _extract_marker_json(lines)

    new_head = subprocess.run(
        ['git', '-C', cwd, 'rev-parse', 'HEAD'],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()

    # HEAD did not move but the tree is dirty: the agent MAY have done the work and could
    # not commit it (codex denies .git writes). Commit on its behalf ONLY when it claimed
    # success (or "nothing to change" over real edits — work, never discarded) and the
    # stream shows no infra failure. A BLOCKED marker or a crashed CLI's half-edit stays
    # dirty + BLOCKED, so the retry ladder's _reset_tree holds.
    if base_head and base_head == new_head:
        dirty = subprocess.run(
            ['git', '-C', cwd, 'status', '--porcelain'], capture_output=True, text=True, check=False
        ).stdout.strip()
        if (
            dirty
            and (payload or {}).get('status') in ('IMPLEMENTED', _nochange.STATUS)
            and _classify_stream_failure(lines, ticket.get('_model'))[0] != 'infra'
        ):
            moved = _commit_uncommitted_work(cwd, ticket)
            if moved:
                new_head = moved

    if base_head and base_head != new_head:
        diff = subprocess.run(
            ['git', '-C', cwd, 'diff', '--name-only', base_head, new_head],
            capture_output=True,
            text=True,
            check=False,
        )
        changed = [f for f in diff.stdout.strip().split('\n') if f] if diff.returncode == 0 else []
    else:
        changed = []

    marker_status = (payload or {}).get('status')
    marker_notes = (payload or {}).get('notes', '')
    error_kind, error_message = '', ''
    if changed:
        status, notes = 'IMPLEMENTED', marker_notes
    elif marker_status == 'IMPLEMENTED':
        # Worker reports done but produced NO commit — usually the ticket was already
        # implemented (a no-op). Treat as done so dependents aren't stuck, but flag it
        # loudly so a genuinely-silent failure isn't hidden behind a clean "done".
        status = 'IMPLEMENTED'
        notes = '⚠ no file changes — already implemented or no-op (verify)'
    elif why := _nochange.accepted(payload, lines, cwd, ticket.get('_model')):
        status, notes = _nochange.STATUS, f'Nothing to change: {why}'
    else:
        status = 'BLOCKED'
        # Honest status: a CLI-level failure (bad API key, overloaded, network) means the
        # agent never really ran — report THAT, not a generic "no changes produced".
        error_kind, error_message = _classify_stream_failure(lines, ticket.get('_model'))
        if error_kind == 'infra':
            # Guard 3's path hint is about what the AGENT saw; on an infra failure the
            # agent never ran, so the hint would be misleading noise. Skip it.
            notes = error_message
        else:
            notes = marker_notes or 'no changes produced'
            # Guard 3: if the ticket referenced paths that don't exist, say so in the block
            # note instead of a generic "no changes" — turns a silent dead-end into a fix hint.
            _pn, _unresolved = _resolve_ticket_paths(ticket, cwd)
            if _pn:
                hint = '; '.join(l.strip(' -') for l in _pn.splitlines() if l.startswith('  - '))
                notes = f'{notes} — ticket path issue: {hint}'
            error_kind, error_message = 'agent', notes

    metrics = _metrics_for(lines, ticket.get('_model'))
    metrics['route'] = 'agent-loop'

    return WorkerResult(
        ticket=ticket,
        status=status,
        files=changed,
        notes=notes,
        metrics=metrics,
        error_kind=error_kind,
        error_message=error_message,
    )


def _credential_refusal_result(ticket: dict, exc: Exception, route: str) -> WorkerResult:
    """NoProjectCredential → a BLOCKED/infra result carrying the refusal message.

    error_kind='infra' is load-bearing: the retry ladder fail-fasts on it, so a
    missing credential can NEVER fall through to another attempt that borrows
    ambient auth (the exact fallback the refusal exists to forbid)."""
    msg = str(exc)
    return WorkerResult(
        ticket=ticket,
        status='BLOCKED',
        files=[],
        notes=msg,
        metrics={'route': route},
        error_kind='infra',
        error_message=msg,
    )


def _run_worker(
    ticket: dict,
    agent_ctx: str,
    cwd: str,
    base_url: str,
    token: str,
    extra_env: dict | None,
    model: str,
    context_pack: str = '',
    lessons: str = '',
    packs: str = '',
    creds: dict | None = None,
    effort: str | None = None,
    knowledge: str = '',
    plan: str = '',
) -> WorkerResult:
    """Spawn a one-shot worker to implement a ticket. Returns WorkerResult.

    `creds` is the per-project credential dict. It is needed IN ADDITION to the
    already-auth-injected extra_env because a Codex stage takes its key from a
    file, never the env — so the key cannot ride extra_env the way Claude's does.
    context_pack (PR 2b) is the sherlock read-only pre-map; it ADDS to the grep pack.
    lessons (ReasoningBank) are this project's recalled past lessons, injected before RULES.
    packs (Enhancement #3) are auto-detected stack guidance bundles, composed onto the role.
    knowledge (PR 3) is the claim's server-rendered product-intent block, injected verbatim."""
    base_head = subprocess.run(
        ['git', '-C', cwd, 'rev-parse', 'HEAD'],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()

    pack = _context_pack(ticket, cwd) if CONTEXT_PACK == '1' else ''
    if pack:
        print(
            f'[varic-runner] Ticket {ticket["id"]}: context pack injected '
            f'({pack.count("  - ")} files).',
            flush=True,
        )
    # Guard 1: correct any wrong file paths in the ticket BEFORE the worker anchors on
    # them (the GE-135 bug). Prepended so it's the first thing the worker reads.
    path_note, _unresolved = _resolve_ticket_paths(ticket, cwd)
    if path_note:
        print(
            f'[varic-runner] Ticket {ticket["id"]}: path check — {path_note.count("  - ")} '
            f'to correct, {path_note.count("  + ")} to create.',
            flush=True,
        )
    # A dialect whose sandbox cannot write .git must not be ORDERED to commit —
    # codex reports honest BLOCKED on finished work when told to do the impossible.
    # The runner commits on its behalf (_commit_uncommitted_work, marker-gated).
    prompt = _worker_prompt(
        ticket,
        agent_ctx,
        path_note + pack + context_pack,
        lessons=lessons,
        packs=packs,
        knowledge=knowledge,
        plan=plan,
        self_commit=_catalog.dialect_for(model) not in _FILE_CREDENTIAL_DIALECTS,
    )
    env = {
        **os.environ,
        'NO_COLOR': '1',
        'TERM': 'dumb',
        'DEVTOOLS_URL': base_url,
        'VARIC_RUNNER_TOKEN': token,
        **_gitident_mod.missing_identity_env(cwd),  # never `<login>@<hostname>`
        **(extra_env or {}),
    }
    ambient_flag = None
    system_prompt_append = None
    if BARE_WORKER == '1':
        # Skip CLAUDE.md auto-discovery; re-inject only the slim worker brief.
        # bare_mode_flag, not a hardcoded --bare: --bare never reads OAuth/keychain
        # creds, so under subscription auth it dies with "Not logged in" (Slice 2,
        # QM_SLICE_2_AUTH_AND_JAIL.md; MULTI_RUNTIME §8). --safe-mode suppresses the
        # same ambient config with auth intact.
        ambient_flag = bare_mode_flag(env)
        wc = _worker_context_text()
        if wc:
            system_prompt_append = wc
            print(
                f'[varic-runner] Ticket {ticket["id"]}: bare mode + slim worker context.',
                flush=True,
            )
    try:
        # Dispatch by MODEL: a harness slot naming a GPT model runs this stage on
        # Codex, a Claude model on Claude Code — same loop, same worktree. full_tools
        # keeps the real HOME because this child runs git/npm (see run_model).
        res = run_model(
            prompt=prompt,
            model=model,
            base_env=env,
            cwd=cwd,
            creds=creds,
            full_tools=True,
            ambient_flag=ambient_flag,
            system_prompt_append=system_prompt_append,
            effort=effort,
        )
    except NoProjectCredential as exc:
        # The refusal, not a crash: the project has no credential, the agent never
        # ran, and falling back to the machine's own login is exactly what the
        # refusal forbids. BLOCKED/infra so the retry ladder stops immediately.
        print(f'[varic-runner] Ticket {ticket["id"]}: {exc}', flush=True)
        return _credential_refusal_result(ticket, exc, 'agent-loop')
    except OSError as exc:
        # Spawn failure (the CLI is missing/broken) — infra, the agent never ran.
        msg = f'could not spawn the {_catalog.dialect_for(model)} CLI: {exc}'
        print(f'[varic-runner] Ticket {ticket["id"]}: {msg}', flush=True)
        return WorkerResult(
            ticket=ticket,
            status='BLOCKED',
            files=[],
            notes=msg,
            metrics={'route': 'agent-loop'},
            error_kind='infra',
            error_message=msg,
        )
    # The parser must know WHICH runtime produced these lines to read them correctly.
    return _parse_worker_result(res.lines, cwd, {**ticket, '_model': model}, base_head)


def _merge_retry_metrics(final: WorkerResult, attempts: list[WorkerResult]) -> WorkerResult:
    """Roll up spend across every attempt so the journal reports TRUE totals, not just
    the last attempt's. Keeps `final`'s ticket/status/files/notes and its non-additive
    metrics (e.g. `route`); sums every additive numeric field across attempts."""
    # Additive across attempts — each attempt spends incrementally. Everything NOT listed
    # here (e.g. `route`) is carried from `final`, not summed.
    additive = ('cost_usd', 'turns', 'input_tokens', 'output_tokens', 'cache_read', 'cache_write')
    metrics = dict(final.metrics)
    for key in additive:
        metrics[key] = sum(float(a.metrics.get(key) or 0) for a in attempts)
    metrics['turns'] = int(metrics['turns'])
    metrics['retries'] = len(attempts) - 1
    return WorkerResult(
        ticket=final.ticket,
        status=final.status,
        files=final.files,
        notes=final.notes,
        metrics=metrics,
        error_kind=final.error_kind,
        error_message=final.error_message,
    )


def _retry_blocked_ticket(
    result: WorkerResult,
    ticket: dict,
    agent_ctx: str,
    cwd: str,
    base_url: str,
    token: str,
    extra_env: dict | None,
    worker_model: str,
    context_pack: str = '',
    lessons: str = '',
    packs: str = '',
    creds: dict | None = None,
    effort: str | None = None,
    knowledge: str = '',
    plan: str = '',
) -> WorkerResult:
    """A BLOCKED from the implementer always means "no changes produced" — it's the only
    path to BLOCKED in _parse_worker_result. On a genuinely-doable ticket the multi-turn
    loop sometimes silently produces nothing where the deterministic one-shot succeeds.
    So before accepting the block: re-roll the implementer once, then force the
    fast-path one-shot. Bounded to ≤2 extra attempts; cost/turns summed across attempts
    so the journal shows real spend.

    NO MODEL ESCALATION. Retry-1 used to jump to a stronger model, which assumed the
    block was a CAPABILITY problem. It rarely is: infra blocks already fail-fast, and
    the real causes — an ambiguous ticket, a path that does not exist, a prompt that
    lied about a precondition — fail identically on a bigger model. Two live failures
    the same day were prompt defects, and the more literal model obeyed the impossible
    instruction MORE faithfully. So the harness's chosen worker model is the model,
    and a re-roll is just a re-roll. Retry-2 stays because a deterministic one-shot is
    a different STRATEGY, not a bigger model."""
    tid = ticket['id']

    # INFRA fail-fast: the CLI/environment failed (rejected key, overloaded, missing
    # binary) — the agent never ran, so retrying on the same dead key/outage only burns
    # a re-spend against the same dead key/outage. Surface the real reason immediately.
    if result.error_kind == 'infra':
        print(
            f'[varic-runner] Ticket {tid}: INFRA failure — {result.error_message} (no retries)',
            flush=True,
        )
        return result

    attempts = [result]

    def _reset_tree():
        # BLOCKED only means "no COMMIT" — a failed attempt can leave UNCOMMITTED edits on
        # disk that the next attempt's `git add -A` would sweep into a blended diff. Reset to
        # committed HEAD before each retry. clean -fd is deliberately WITHOUT -x: -x would
        # also delete .git/info/exclude'd paths, which is exactly where _protect_worktree
        # records runner-injected artifacts (node_modules symlink, .varic-askpass.sh,
        # CODEBASE_RULEBOOK.md). -fd skips excluded paths, preserving them.
        _git(['-C', cwd, 'reset', '--hard'], check=False)
        _git(['-C', cwd, 'clean', '-fd'], check=False)

    # Retry 1: re-roll the agent loop on the WORKER's own model. _run_worker recomputes
    # base_head from current HEAD, so re-running on the same worktree is safe.
    print(
        f'[varic-runner] Ticket {tid}: no changes produced — re-rolling the implementer '
        f'once on its own model.',
        flush=True,
    )
    _reset_tree()
    retry = _run_worker(
        ticket,
        agent_ctx,
        cwd,
        base_url,
        token,
        extra_env,
        worker_model,
        context_pack=context_pack,
        lessons=lessons,
        packs=packs,
        creds=creds,
        effort=effort,
        knowledge=knowledge,
        plan=plan,
    )
    attempts.append(retry)
    if retry.status != 'BLOCKED':
        return _merge_retry_metrics(retry, attempts)

    # Retry 2: force the deterministic fast-path one-shot. This deliberately ignores the
    # FAST_PATH env gate — it's the reliability fallback, fires only after a real block
    # (rare), and is the explicit last resort before giving up.
    # Reset BEFORE reading the files so the fast-path's snapshot matches the pristine HEAD
    # tree it will actually edit — retry-1's discarded uncommitted edits must not leak into
    # the prompt OR the `git add -A` commit.
    _reset_tree()
    files = []
    for path, _ in _relevant_files(ticket, cwd)[:3]:
        try:
            with open(os.path.join(cwd, path)) as f:
                files.append((path, f.read()))
        except OSError:
            pass
    if files:
        print(
            f'[varic-runner] Ticket {tid}: still no changes — forcing fast-path one-shot.',
            flush=True,
        )
        try:
            fp = _run_fast_path(
                ticket, cwd, files, worker_model, extra_env, creds=creds, effort=effort
            )
            if fp is not None:  # done, or a stuck answer named
                attempts.append(fp)
                return _merge_retry_metrics(fp, attempts)
        except NoProjectCredential as exc:
            # Convert the refusal, never continue past it: no further attempt may
            # run on borrowed ambient auth.
            print(f'[varic-runner] Ticket {tid}: {exc}', flush=True)
            blocked = _credential_refusal_result(ticket, exc, 'fast-path')
            attempts.append(blocked)
            return _merge_retry_metrics(blocked, attempts)
        except Exception as exc:
            print(f'[varic-runner] Ticket {tid}: forced fast-path crashed ({exc!r}).', flush=True)

    # All retries still BLOCKED — keep the ORIGINAL block note but report summed spend.
    return _merge_retry_metrics(result, attempts)


def _sanitize(text: str) -> str:
    """Cap git stderr for a user-facing note. Any secret is supplied via askpass, never the URL,
    so it can't appear here — but keep it short and single-lined regardless."""
    return ' '.join((text or '').split())[:300]


def _lockfile_sig(proj_dir: str) -> str:
    """A signature of `proj_dir`'s resolved dependency set: the content hash of its lockfile
    (npm/yarn/pnpm) or — if none — of its package.json dependency blocks. '' if nothing to hash.
    Used to decide whether a shared node_modules can be safely borrowed (same sig ⇒ same deps)."""
    for lf in ('package-lock.json', 'yarn.lock', 'pnpm-lock.yaml'):
        p = os.path.join(proj_dir, lf)
        if os.path.isfile(p):
            try:
                with open(p, 'rb') as f:
                    return hashlib.sha1(f.read()).hexdigest()
            except OSError:
                return ''
    pkg = os.path.join(proj_dir, 'package.json')
    if os.path.isfile(pkg):
        try:
            with open(pkg) as f:
                d = json.load(f)
            deps = json.dumps(
                {
                    k: d.get(k, {})
                    for k in ('dependencies', 'devDependencies', 'optionalDependencies')
                },
                sort_keys=True,
            )
            return hashlib.sha1(deps.encode()).hexdigest()
        except (OSError, ValueError):
            return ''
    return ''


def _npm_install(proj_dir: str) -> bool:
    """Run an ISOLATED dependency install in `proj_dir` (never a shared/symlinked dir).
    `npm install` regenerates node_modules for the exact package.json in this worktree — used
    when a stream added/updated a package so a borrowed install would be stale. Returns True on
    success; missing npm / offline / timeout / non-zero → False (caller SKIPs, never false-fails).
    Never raises."""
    try:
        r = subprocess.run(
            ['npm', 'install', '--no-audit', '--no-fund'],
            cwd=proj_dir,
            capture_output=True,
            text=True,
            timeout=600,
            env={**os.environ, 'NO_COLOR': '1'},
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def _provision_worktree_deps(proj_dir: str, shared_proj_dir: str) -> str:
    """Make node_modules available in `proj_dir` (a throwaway worktree checkout) so its build
    tool (vite/tsc/…) resolves, WITHOUT ever mutating the shared install. Returns 'ready' (go
    build) or 'skip' (no clean way to provision → caller must SKIP the gate, never false-fail).

    A fresh `git worktree` has no node_modules (git-ignored). Strategy:
      - deps UNCHANGED from the shared checkout (lockfiles match) → symlink its node_modules
        (instant, read-only use — the common case);
      - deps CHANGED (a stream added/updated a package) → the borrow would be stale (missing the
        new package → a misleading `cannot resolve …`), so do a real, ISOLATED `npm install` in
        the worktree (its own dir);
      - neither possible (nothing to borrow AND can't install) → 'skip'.
    """
    local_nm = os.path.join(proj_dir, 'node_modules')
    if os.path.isdir(local_nm):
        return 'ready'
    shared_nm = os.path.join(shared_proj_dir, 'node_modules') if shared_proj_dir else ''
    shared_ok = bool(shared_nm) and os.path.isdir(shared_nm)
    sig_local = _lockfile_sig(proj_dir)
    deps_match = shared_ok and sig_local != '' and sig_local == _lockfile_sig(shared_proj_dir)
    if shared_ok and deps_match:
        try:
            os.symlink(shared_nm, local_nm)
            return 'ready'
        except OSError:
            pass  # fall through to a real install
    # deps changed, or nothing safe to borrow → a real isolated install (only paid when needed)
    if _npm_install(proj_dir):
        return 'ready'
    # install unavailable (offline / no npm). Only borrow when deps genuinely match — a stale
    # borrow would produce a misleading "cannot resolve <new package>" build failure.
    if shared_ok and deps_match and not os.path.isdir(local_nm):
        try:
            os.symlink(shared_nm, local_nm)
            return 'ready'
        except OSError:
            pass
    return 'skip'


def _ensure_clone_deps() -> None:
    """Warm the shared per-project clone's node_modules (root + frontend/ pair) so the
    seeded build gate can BORROW it (symlink) at gate time instead of paying an install.
    Cloud-only: inert under VARIC_LOCAL_REPO (never install into the user's own checkout),
    in legacy shared-checkout mode, and behind the VARIC_WARM_DEPS kill-switch. Sidecar
    marker/lock files live under REPOS_DIR/.deps-meta/<slug>/{root,frontend}.{sig,lock}
    (never inside the clone → its git status stays clean; per-slug dirs can't collide).
    Concurrency-safe across run cells via flock; the lockfile sig is recomputed UNDER the
    lock (TOCTOU) and the marker is written only after a SUCCESSFUL install. Fail-soft:
    missing npm/lockfile/marker → skip with a log line, never raise. Cheap when warm."""
    if WARM_DEPS != '1' or LOCAL_REPO or PER_PROJECT_REPO != '1':
        return

    slug = os.path.basename(REPO_ROOT.rstrip('/'))
    meta_dir = os.path.join(REPOS_DIR, '.deps-meta', slug)
    try:
        os.makedirs(meta_dir, exist_ok=True)
    except OSError:
        return

    for sub in ('', 'frontend'):
        proj = REPO_ROOT if not sub else os.path.join(REPO_ROOT, sub)
        if not os.path.isfile(os.path.join(proj, 'package.json')):
            continue
        name = 'frontend' if sub else 'root'
        marker = os.path.join(meta_dir, f'{name}.sig')

        def _warm(sig: str) -> bool:
            if not sig:
                return False
            try:
                with open(marker) as f:  # noqa: B023
                    return f.read().strip() == sig and os.path.isdir(
                        os.path.join(proj, 'node_modules')  # noqa: B023
                    )
            except OSError:
                return False

        pre_sig = _lockfile_sig(proj)
        if not pre_sig or _warm(pre_sig):
            continue

        lock_path = os.path.join(meta_dir, f'{name}.lock')
        try:
            with open(lock_path, 'w') as lock_file:
                fcntl.flock(lock_file, fcntl.LOCK_EX)
                # Recompute UNDER the lock: a concurrent cell may have just installed
                # (marker now warm) or fetched a lockfile change (pre-lock sig stale).
                sig = _lockfile_sig(proj)
                if not sig or _warm(sig):
                    continue
                print(f'[varic-runner] Warming shared clone deps in {proj} ...', flush=True)
                if _npm_install(proj):
                    try:
                        with open(marker, 'w') as f:
                            f.write(sig)
                    except OSError:
                        pass
                else:
                    print(
                        f'[varic-runner] Clone deps warm-up skipped — npm install '
                        f'unavailable/failed in {proj}.',
                        flush=True,
                    )
        except OSError:
            continue


def _build_test_gate(wt_dir: str, shared_dir: str = '') -> tuple[bool, str]:
    """Mandatory post-rebase gate (council: build/test green, acceptance_criteria advisory).
    Runs `npm run build` if a build script exists; otherwise passes (nothing to check).
    `shared_dir` is the runner's own installed checkout, borrowed (symlinked) for node_modules
    when the stream's deps are unchanged — a fresh worktree has none, else the build tool
    (vite/tsc/…) would resolve to nothing (`sh: vite: command not found`)."""
    pkg = os.path.join(wt_dir, 'package.json')
    if not os.path.exists(pkg):
        return True, 'no build configured'
    try:
        with open(pkg) as f:
            scripts = json.load(f).get('scripts') or {}
    except (ValueError, OSError):
        return True, 'unreadable package.json'
    if 'build' not in scripts:
        return True, 'no build script'
    # A fresh worktree has no node_modules → the build tool wouldn't resolve. Provision deps
    # first (symlink the shared install when deps match; isolated install when a stream added a
    # package); SKIP if neither is possible — a missing environment must never wedge a sync/ship,
    # only a genuine build error should.
    if _provision_worktree_deps(wt_dir, shared_dir) == 'skip':
        return True, 'node_modules unavailable (no shared install / offline) — build gate skipped'
    try:
        r = subprocess.run(
            ['npm', 'run', 'build'], cwd=wt_dir, capture_output=True, text=True, timeout=600
        )
    except subprocess.TimeoutExpired:
        return False, 'build timed out'
    except FileNotFoundError:
        # npm isn't on PATH (e.g. the packaged desktop runner inherited the stripped
        # macOS GUI PATH). A missing build tool must never wedge a sync/ship — skip
        # the gate instead of surfacing a cryptic FileNotFoundError as a merge note.
        # NOTE: only "not found" skips. A present-but-broken npm (PermissionError,
        # ENOEXEC, ...) is a real environment fault — let it propagate to the caller's
        # failed-op handler rather than masquerading as a passed gate.
        return True, 'npm not found on PATH — build gate skipped'
    return r.returncode == 0, (r.stderr or r.stdout)[-500:]


def _fix_attempt(
    ticket: dict,
    fails: list[str],
    cwd: str,
    base_url: str,
    token: str,
    model: str,
    extra_env: dict | None = None,
    creds: dict | None = None,
    effort: str | None = None,
) -> None:
    """Spawn a fix worker to address lint failures in the worktree."""
    tid = ticket['id']
    fail_str = '\n'.join(f'- {f}' for f in fails)
    prompt = (
        f'Your change to ticket {tid} failed these automated checks:\n{fail_str}\n\n'
        'Fix them in this worktree. Re-read the files you modified.\n'
        'Commit the fix: git add -A && git commit --amend --no-edit\n\n'
        'Then print the RESULT block:\n'
        '<<<RESULT>>>\n'
        '{"status":"IMPLEMENTED","files":["path",...],"notes":"fixed"}\n'
        '<<<END>>>'
    )
    env = {
        **os.environ,
        'NO_COLOR': '1',
        'TERM': 'dumb',
        'DEVTOOLS_URL': base_url,
        'VARIC_RUNNER_TOKEN': token,
        **_gitident_mod.missing_identity_env(cwd),
        **(extra_env or {}),
    }
    try:
        run_model(
            prompt=prompt,
            model=model,
            base_env=env,
            cwd=cwd,
            creds=creds,
            full_tools=True,
            timeout=_own_server_mod.call_timeout(model, 180),
            effort=effort,
        )
    except subprocess.TimeoutExpired:
        print(f'[varic-runner] Fix attempt timed out on {tid} — killed.', flush=True)


def _rebase_with_review_model(
    ticket: dict,
    ticket_branch: str,
    run_branch: str,
    cwd: str,
    base_url: str,
    token: str,
    extra_env: dict | None,
    model: str,
    creds: dict | None = None,
    effort: str | None = None,
) -> bool:
    """Ask the run's REVIEW model to rebase the ticket branch onto run_branch (a judgment
    call on a conflict, not implementation). Returns True if clean."""
    tid = ticket['id']
    prompt = (
        f'The branch for ticket {tid} has a merge conflict with {run_branch}.\n\n'
        f'1. Run: git rebase {run_branch}\n'
        '2. Resolve conflicts — keep both sides for additive changes '
        '(new files, new endpoints, new components).\n'
        '3. Re-verify that the ticket feature is fully intact.\n'
        '4. Commit and report one of: REBASED_CLEAN | REBASED_RESOLVED | BLOCKED\n\n'
        'If BLOCKED, run: git rebase --abort'
    )
    env = {
        **os.environ,
        'NO_COLOR': '1',
        'TERM': 'dumb',
        'DEVTOOLS_URL': base_url,
        'VARIC_RUNNER_TOKEN': token,
        **_gitident_mod.missing_identity_env(cwd),
        **(extra_env or {}),
    }
    # DISPATCH: `model` comes off the HARNESS (review_model), so calling the
    # Claude adapter directly would have run `claude --model gpt-…` with the
    # project's Anthropic env applied the moment RUNNABLE_RUNTIMES widened — the
    # exact cross-vendor credential hole. run_model owns runtime selection,
    # credential delivery and strip_foreign_credentials. full_tools=True: this
    # child runs `git rebase` in the worktree and needs the real HOME. For claude
    # models this is byte-identical to the old direct call — same adapter, same
    # four arguments, every other kwarg left to the adapter's defaults (verified
    # against run_model's claude/full_tools branch).
    res = run_model(
        prompt=prompt,
        model=model,
        base_env=env,
        cwd=cwd,
        creds=creds,
        full_tools=True,
        effort=effort,
    )
    text = res.text
    return 'REBASED_CLEAN' in text or 'REBASED_RESOLVED' in text


def _patch_ticket_status(
    tid: str,
    new_status: str,
    base_url: str,
    headers: dict,
    cost_usd: float | None = None,
    turns: int | None = None,
    note: str | None = None,
    review_note: str | None = None,
) -> None:
    payload = {'current_status': 'in_progress', 'new_status': new_status}
    if cost_usd is not None:
        payload['last_cost_usd'] = round(cost_usd, 6)
    if turns is not None:
        payload['last_turns'] = turns
    if note is not None:
        payload['last_run_note'] = note[:600]
    if review_note is not None:
        payload['review_note'] = review_note[:600]
    try:
        requests.patch(
            f'{base_url}/api/devtools/runner/tickets/{tid}/',
            json=payload,
            headers=headers,
            timeout=20,
        )
    except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
        print(f'[varic-runner] Warning: could not PATCH ticket {tid} → {new_status}', flush=True)


def _implement_batch(
    ticket_ids: list[str],
    worktree_path: str,
    branch: str,
    run_db: str | None,
    first_job_id: int,
    base_url: str,
    token: str,
    headers: dict,
    *,
    model_config: dict,
    anthropic_key: str = '',
    claude_creds: dict = None,
    rulebook_export: str = '',
    responsive_profile: dict = None,
    job_ids: list[int] = None,
    reasoningbank_mode: str = 'off',
    stream_name: str = '',
    claim_domain_tag: str = '',
    knowledge_block: str = '',
    plan_block: str = '',
    lease_lost: threading.Event | None = None,
) -> BatchResult:
    """Python-dispatch orchestrator: implements tickets via direct workers.

    `stream_name` / `claim_domain_tag` come off the claim (NextJobOut, both additive and
    defaulted) and only scope ReasoningBank recall — see _ticket_tag_hints.

    `knowledge_block` is the project's product intent, rendered server-side at claim by
    knowledge_core.render_knowledge (§2.4 injection surface 3 — the runner stays dumb and
    injects the string verbatim). Additive and defaulted: an older control plane sends
    nothing and every prompt is byte-identical to before.

    `plan_block` is the same arrangement for the plan a human approved at Build
    (CHAT_MODES_V1_PLAN §7): rendered server-side at claim from the SNAPSHOT taken when the
    tickets were created — never the plan's current bytes — so the worker can only ever see
    what was actually blessed. '' for every ticket not built from a plan."""
    worker_model = model_config['worker']
    review_model = model_config['review_model']
    # Per-slot reasoning effort off the harness (FB-19); the review-stage
    # identity gate is module-level _review_stage_effort.
    worker_effort = model_config.get('worker_effort')
    review_effort = model_config.get('review_effort')
    # ticket id → job id (positional, same claim payload) for ReasoningBank source_job provenance.
    job_for_ticket = dict(zip(ticket_ids, job_ids)) if job_ids else {}  # noqa: B905
    print(
        f'[varic-runner] Python orchestrator: dispatching {len(ticket_ids)} ticket(s).', flush=True
    )

    extra_env: dict[str, str] = {}
    if run_db:
        extra_env['POSTGRES_DB'] = run_db
        extra_env['COMPOSE_PROJECT_NAME'] = f'varic-run{os.getenv("VARIC_TAG", "")}-{first_job_id}'
    # Per-project Claude auth for every worker/fix/rebase subprocess (concurrency-safe).
    # Prefer the full creds dict (auth_mode-aware); fall back to the bare api key for
    # legacy callers. apply_claude_auth picks OAuth-token vs api-key per auth_mode.
    apply_claude_auth(
        extra_env, claude_creds or ({'anthropic_key': anthropic_key} if anthropic_key else None)
    )

    try:
        all_tickets = _fetch_tickets(base_url, headers)
    except Exception as exc:
        print(f'[varic-runner] Error fetching tickets: {exc}', flush=True)
        return BatchResult(done=[], blocked=list(ticket_ids))

    tickets: dict[str, dict] = {}
    for tid in ticket_ids:
        if tid in all_tickets:
            tickets[tid] = all_tickets[tid]
        else:
            print(
                f'[varic-runner] Warning: ticket {tid} not in runner ticket list — skipping.',
                flush=True,
            )

    if not tickets:
        return BatchResult(done=[], blocked=list(ticket_ids))

    chains = _group(list(tickets.keys()), tickets)
    single = len(ticket_ids) == 1

    # Discriminator for the /tmp/varic-wt-{job_num}-{tid} worktree dirs. Was PARSED back out of
    # the branch's last dash-segment — the job id only while the branch is named after the job.
    # A base-branch lane yielded the STREAM id, colliding across concurrent runs on that lane.
    job_num = str(first_job_id)

    # Everything above is decided ONCE for this batch. Everything below runs in up to four
    # chain threads at once, and `shared` holds the only objects they all write to — see
    # chaincontext.SharedState for which of its two locks guards which field.
    shared = SharedState()
    # ReasoningBank per-mode behavior (master kill already folded into reasoningbank_mode
    # upstream). off → nothing; shadow → CAPTURE + COMPUTE recall but NEVER inject (record
    # the would-have-injected ids for later comparison), distill SUPPRESSED to stay ~free;
    # on → full inject + capture + distill. In shadow the produced PR/diff is byte-identical
    # to off (no lesson text reaches any prompt).
    rb_recall = reasoningbank_mode in ('shadow', 'on')  # compute /runner/lessons/ GET
    rb_inject = reasoningbank_mode == 'on'  # put recalled lessons into prompts
    rb_capture = reasoningbank_mode in ('shadow', 'on')  # POST captured lessons
    # Distill only when ON — and only with a model belonging to the vendor this run is
    # already using. `distill_model` is '' for any provider we cannot name a cheap model
    # for, and that alone disables distillation: a wrong-vendor spend is worse than no
    # distilled lesson (see _lesson_distill_model).
    distill_model = _lesson_distill_model(worker_model)
    rb_distill = reasoningbank_mode == 'on' and LESSON_DISTILL == '1' and bool(distill_model)
    if reasoningbank_mode == 'on' and LESSON_DISTILL == '1' and not distill_model:
        print(
            f'[varic-runner] reasoningbank: no cheap same-vendor model for worker '
            f'{worker_model!r} — distillation SKIPPED (deterministic lessons still '
            f'captured).',
            flush=True,
        )
    packs_on = PACKS == '1'  # per-project stack-pack composition master switch

    # The read-only half of what `run_chain` used to reach out of this frame. Frozen and
    # keyword-only: thirty fields is too many to trust to position, and not one of them was
    # ever rebound by the closure this replaces.
    batch = BatchConfig(
        branch=branch,
        job_num=job_num,
        first_job_id=first_job_id,
        worktree_path=worktree_path,
        single=single,
        base_url=base_url,
        token=token,
        headers=headers,
        tickets=tickets,
        job_for_ticket=job_for_ticket,
        knowledge_block=knowledge_block,
        plan_block=plan_block,
        rulebook_export=rulebook_export,
        responsive_profile=responsive_profile,
        claim_domain_tag=claim_domain_tag,
        stream_name=stream_name,
        model_config=model_config,
        worker_model=worker_model,
        review_model=review_model,
        worker_effort=worker_effort,
        review_effort=review_effort,
        extra_env=extra_env,
        claude_creds=claude_creds,
        reasoningbank_mode=reasoningbank_mode,
        rb_recall=rb_recall,
        rb_inject=rb_inject,
        rb_capture=rb_capture,
        rb_distill=rb_distill,
        distill_model=distill_model,
        packs_on=packs_on,
        lease_lost=lease_lost,
    )

    if len(chains) <= 1:
        if chains:
            run_chain(chains[0], batch, shared)
    else:
        workers = _own_server_mod.workers(model_config, len(chains))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            # The SAME `batch` and `shared` reach every thread — not copies. `shared` is the
            # sharing; copying it would leave each thread appending to its own dead list
            # while every test still passed.
            list(pool.map(lambda c: run_chain(c, batch, shared), chains))

    print(
        f'[varic-runner] Python orchestrator complete: done={shared.done_ids}, '
        f'blocked={shared.blocked_ids}',
        flush=True,
    )
    return BatchResult(
        done=shared.done_ids,
        blocked=shared.blocked_ids,
        logs=shared.ticket_logs,
        recalled=shared.recalled_map,
        errors=shared.batch_errors,
        files=shared.ticket_files,
        review_notes=shared.review_notes,
    )


# Delivery comms — the bodies live in post_retry.py (file-size ratchet: main.py may
# only shrink). Re-exported so Phase 1, report.py and the suite keep the one address
# `main._post_with_retry` / `main._heartbeat_loop`; unit tests patch post_retry's
# requests/time.
_post_retry_mod = _seam_module('post_retry')
_stop_mod = _seam_module('stop')
_gitident_mod = _seam_module('gitident')
_post_with_retry = _post_retry_mod._post_with_retry
_heartbeat_loop = _post_retry_mod._heartbeat_loop
_post_scan_result = _post_retry_mod._post_scan_result


# ─── Branch / PR naming (conventional, human-readable) ───────────────────────
#
# The rules themselves live in pr_naming.py; re-exported here because delivery.py,
# _run_cell and the tests all reach for them as `main._pr_naming` / `main._job_branch`.
_pr_naming_mod = _seam_module('pr_naming')
_naming_type = _pr_naming_mod._naming_type
_branch_slug = _pr_naming_mod._branch_slug
_job_branch = _pr_naming_mod._job_branch
_pr_naming = _pr_naming_mod._pr_naming


# ─── Run cell (shared scaffold for both orchestrator paths) ──────────────────


def _legacy_orchestrator_run(prompt: str, env: dict, cwd: str, creds: dict | None, model: str):
    """The legacy `llm` path's single orchestrator session (RUN_COMMAND).

    DISPATCH: through run_model, never _rt_claude directly — run_model owns
    runtime selection, credential delivery and strip_foreign_credentials, so a
    non-Claude model can never be handed to `claude` with the project's
    Anthropic env applied. full_tools=True: this child runs git/npm in the
    worktree and needs the real HOME plus the caller-assembled env
    (DEVTOOLS_URL, VARIC_RUNNER_TOKEN, run-DB vars). For claude models this is
    byte-identical to the old direct call — same adapter, same four arguments,
    every other kwarg left to the adapter's defaults (verified against
    run_model's claude/full_tools branch). Extracted so the dispatch is
    testable per-site (test_dispatch_sites.py)."""
    return run_model(
        prompt=prompt, model=model, base_env=env, cwd=cwd, creds=creds, full_tools=True
    )


def _run_cell(data: dict, token: str, base_url: str, headers: dict) -> None:
    """Execute a single run cell: worktree → run DB → orchestrate → push → PR → drop DB → cleanup."""
    # ONE claim, one set of materialised env names. Cleared here — the run boundary —
    # rather than inside `_materialise_local_env_files`, which is called once per
    # sub-worktree: clearing there dropped names the parent worktree still had on disk.
    # The runner is long-lived and serves many projects, so it must not persist either.
    _MATERIALISED_ENV_FILES.clear()
    # Support both old single-job and new batch response.
    job_ids: list[int] = data.get('job_ids') or [data['job_id']]
    ticket_ids: list[str] = data.get('ticket_ids') or [data['ticket_id']]
    first_job_id = job_ids[0]

    # Base-branch mode: every claim in a run-all drain shares the server-provided base
    # branch, so dependent tickets branch off code that already has their prereqs and the
    # run yields ONE PR. Falls back to a per-job branch when off or absent.
    server_base = data.get('base_branch')
    use_base_branch = BASE_BRANCH == '1' and bool(server_base)
    # Per-job branch is named off the first ticket title (feat|fix/<slug>-j<id>);
    # ticket_titles is additive/optional on the claim — an older control plane
    # sends none and we fall back to the legacy runner/job-<id>. In base-branch
    # mode the runner does not name anything: `server_base` is used VERBATIM,
    # whatever shape the control plane minted it in.
    branch = (
        server_base if use_base_branch else _job_branch(data.get('ticket_titles'), first_job_id)
    )
    # FB-27/FB-30: the claimed lane works on a branch the USER owns. Only ever true when we
    # advertised `user-branch` (RUNNER_CAPS) — the control plane withholds these lanes
    # otherwise — and only meaningful in base-branch mode, where `branch` IS that ref.
    user_owned_branch = bool(data.get('base_branch_is_user_owned')) and use_base_branch

    # Delivery host. Single predicate fed by BOTH paths: the M1 env flag (VARIC_LOCAL_REPO)
    # and the M2 per-project claim field (execution_mode). Either being 'local' → local delivery.
    is_local_delivery = bool(LOCAL_REPO) or data.get('execution_mode') == 'local'

    # Routing-invariant guard (CONTRACT.md §invariant): a cloud runner (no
    # VARIC_LOCAL_REPO) must NEVER silently process a local claim — it would skip
    # push and leave the branch in a throwaway clone = silent loss. Refuse loudly:
    # mark the job(s) failed and skip the cell.
    if data.get('execution_mode') == 'local' and not LOCAL_REPO:
        msg = (
            'REFUSED: execution_mode=local claim but VARIC_LOCAL_REPO is unset. '
            'A cloud runner must not process a local claim (would lose the branch). '
            'Set VARIC_LOCAL_REPO or route this project to a local runner.'
        )
        _post_retry_mod.refuse_jobs(_post_with_retry, base_url, headers, job_ids, msg)
        return

    # Model config: the resolved harness the control plane stamps on the claim. A claim with
    # no harness, or one that names no worker or review model, has selected nothing, and is
    # refused rather than run on a tier's Claude models (R577).
    harness = data.get('harness')
    if not (
        isinstance(harness, dict) and harness.get('worker_model') and harness.get('review_model')
    ):
        msg = f'REFUSED: {NO_MODEL}'
        _post_retry_mod.refuse_jobs(_post_with_retry, base_url, headers, job_ids, msg)
        return
    model_config = _harness_to_config(harness)
    print(
        f'[varic-runner] Harness: {harness.get("name") or "unnamed"} '
        f'(worker={model_config["worker"]}'
        f'{" @" + model_config["worker_effort"] if model_config.get("worker_effort") else ""}, '
        f'review={model_config["review_model"]}'
        f'{" @" + model_config["review_effort"] if model_config.get("review_effort") else ""}, '
        f'premap={model_config["premap"]}, arch_review={model_config["arch_review"]})',
        flush=True,
    )

    # Warm workspace: keep the shared clone's node_modules current per claim (cheap sig
    # compare when warm; flock'd install on lockfile change). Inert in LOCAL_REPO mode.
    _ensure_clone_deps()

    # ReasoningBank recall scoping, off the claim. Both fields are additive and default
    # to '' (VERTICALS_TO_KNOWLEDGE_PLAN §2.5), so an older control plane that sends
    # neither recalls exactly as it does today. Consumed by _ticket_tag_hints.
    stream_name = data.get('stream_name') or ''
    claim_domain_tag = data.get('domain_tag') or ''

    # Product intent (VERTICALS_TO_KNOWLEDGE_PLAN §2.4, injection surface 3): both control
    # planes render the project's blessed KB into the claim; the runner injects the string
    # verbatim into the worker + reviewer prompts and never re-derives it. Absent/null field
    # (older control plane, or a project with an empty KB) → '' → prompts unchanged.
    knowledge_block = data.get('knowledge_block') or ''
    if knowledge_block:
        print(
            f'[varic-runner] Product intent: {len(knowledge_block)} chars injected from the claim.',
            flush=True,
        )

    # The approved plan (CHAT_MODES_V1_PLAN §7, slice 2). The control plane renders it at
    # claim from the snapshot taken when Build was pressed and ships it BESIDE
    # knowledge_block — additive at the PAYLOAD level, never a new field on the frozen
    # ticket schemas, and never something the runner fetches. Absent/empty (an ordinary
    # ticket, an older control plane, or a failed server-side provenance check) -> '' ->
    # every worker prompt is byte-identical to before.
    plan_block = data.get('plan_block') or ''
    if plan_block:
        print(
            f'[varic-runner] Approved plan: {len(plan_block)} chars injected from the claim.',
            flush=True,
        )

    # Per-project ReasoningBank mode (off|shadow|on). The server stamps the EFFECTIVE mode
    # on the claim; resolve it here. The global VARIC_REASONINGBANK is the MASTER KILL:
    # if it's not '1', force 'off' regardless of the claim. Absent claim field (older
    # control plane) → 'off' for back-compat. See _implement_batch for the per-mode behavior.
    reasoningbank_mode = data.get('reasoningbank_mode') or 'off'
    if REASONINGBANK != '1':
        reasoningbank_mode = 'off'
    if reasoningbank_mode not in ('off', 'shadow', 'on'):
        reasoningbank_mode = 'off'

    # Per-project delivery mode (pr|branch): the server stamps it on the claim. 'pr' (or an
    # absent field from an older control plane) → open a PR after pushing; 'branch' → stop at
    # the pushed branch. Only consulted on the has_github_creds delivery path below (all cloud
    # runs + the local+creds opt-in); a creds-less local run never pushes, so it's a no-op.
    delivery_mode = data.get('delivery_mode') or 'pr'
    if delivery_mode not in ('pr', 'branch'):
        delivery_mode = 'pr'
    # R11 branch-fidelity: a coding-agent node can target a specific base branch to fork the
    # work off (branch mode) and to open its PR into (pr mode). '' ⇒ the repo default branch
    # (unchanged behavior for every stream / classic run, which never set it).
    delivery_base = (data.get('delivery_base_branch') or '').strip()
    if ORCHESTRATOR != 'python':
        # The legacy LLM path runs one orchestrator session on the harness writer and
        # nothing else of model_config. Warn loudly rather
        # than let the UI imply an effect this runner won't deliver.
        print(
            f"[varic-runner] WARNING: orchestrator='{ORCHESTRATOR}' ignores the intelligence "
            f'level — set VARIC_ORCHESTRATOR=python for the tier to take effect.',
            flush=True,
        )

    print(
        f'[varic-runner] Jobs {job_ids}: {"using base branch" if use_base_branch else "creating branch"} '
        f"'{branch}' and running {RUN_COMMAND} {' '.join(ticket_ids)} ..."
    )

    # Per-run lock: one run ID processed once, whichever runner races for it.
    run_lock_path = f'/tmp/varic-run{os.getenv("VARIC_TAG", "")}-{first_job_id}.lock'
    run_lock_file = open(run_lock_path, 'w')
    try:
        fcntl.flock(run_lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(f'[varic-runner] Run {first_job_id} already being processed — skipping.')
        run_lock_file.close()
        return
    run_lock_file.write(str(os.getpid()))
    run_lock_file.flush()

    # Per-project credentials (GE-NEW-6); none set: ambient ones. Refused: the run is refused.
    try:
        creds = _fetch_credentials(base_url, headers) or {}
    except _creds.Refused as exc:
        _post_retry_mod.refuse_jobs(_post_with_retry, base_url, headers, job_ids, str(exc))
        run_lock_file.close()
        return
    cred_github_token = creds.get('github_token') or ''
    cred_anthropic_key = creds.get('anthropic_key') or ''
    cred_github_repo = creds.get('github_repo') or ''
    cred_default_branch = creds.get('default_branch') or 'main'

    # Create an isolated worktree for this run so two concurrent runs
    # never share a working tree or git index (fixes S2).
    worktree_path = f'/tmp/varic-worktree{os.getenv("VARIC_TAG", "")}-{first_job_id}'
    _git(['worktree', 'prune'], check=False)
    # `prune` only DEREGISTERS worktrees whose directory vanished. It cannot remove a
    # directory git never knew about — and that is the state that wedges a job forever:
    # `git worktree add` refuses ("already exists"), the job fails `infra`, the ticket is
    # blocked, and every retry hits the identical directory. Seen live 2026-08-16: a
    # /tmp/varic-worktree-7 husk left on Aug 9 blocked job 7 a week later, because the
    # path is keyed on a job id that comes round again.
    #
    # So a path git does not list as a worktree is debris: cleared. Never a REGISTERED one
    # (someone's in-flight work); failures swallowed, so this can only help.
    if os.path.exists(worktree_path):
        listed = _git(['worktree', 'list', '--porcelain'], check=False)
        # LINE MATCH, not substring: paths end in a variable-width job id, so a bare `in`
        # read /tmp/varic-worktree-7 as REGISTERED while job 71 ran -- the 2026-08-16 wedge.
        if not _worktree_registered(listed.stdout or '', worktree_path):
            print(
                f'[varic-runner] Clearing orphaned worktree dir (git does not track it): '
                f'{worktree_path}',
                flush=True,
            )
            shutil.rmtree(worktree_path, ignore_errors=True)
    # Unborn-branch guard (LOCAL delivery only): seed a first commit on a zero-commit
    # repo — onto the configured default branch — so every worktree branch below has a
    # base ref (run-scoped — one call covers all three branches). Returns a diagnostic
    # (kept for the fail_log) when it deliberately does not seed. Cloud-from-scratch is
    # Phase 2; until then a cloud empty repo keeps the pre-existing hard-fail.
    seed_diag = _ensure_repo_has_commit(cred_default_branch) if is_local_delivery else None
    # Captured AFTER the guard: the seed may have just created the default branch on a
    # previously-unborn HEAD (`git init` leaves master; the PR --base must match reality).
    original_branch = _current_branch()
    # R11 branch-fidelity: coding-agent nodes fork the work off `delivery_base` (branch mode) and
    # PR into it (pr mode). Everything else (streams, classic runs) leaves delivery_base '' so
    # fork_base is the repo default — byte-identical to the prior behaviour. The accumulating
    # `refs/heads/{branch}` preference below is unchanged (a coding run's fresh work branch never
    # pre-exists, so it always falls through to fork_base).
    fork_base = delivery_base or cred_default_branch
    pr_base = delivery_base or original_branch  # PR mode opens the PR INTO this branch

    worktree_result, attach_refusal = _attach_mod.attach_worktree(
        branch=branch,
        worktree_path=worktree_path,
        user_owned_branch=user_owned_branch,
        use_base_branch=use_base_branch,
        is_local_delivery=is_local_delivery,
        fork_base=fork_base,
        cred_default_branch=cred_default_branch,
    )
    if worktree_result.returncode != 0:
        print(
            f'[varic-runner] Warning: could not create worktree at {worktree_path}: {worktree_result.stderr.strip()}'
        )
        # FB-27/FB-30: on a user-owned branch there is no fallback to try. The generic retry
        # below would attach to the ref anyway, which is exactly what we already refused (or
        # already attempted) — retrying it would either repeat the failure with a worse message
        # or, worse, proceed on a branch we decided not to touch.
        worktree_result2 = worktree_result if attach_refusal else None
        if worktree_result2 is None:
            print('[varic-runner] Falling back to existing branch...')
            # Branch may already exist — try adding worktree on the existing branch.
            worktree_result2 = _git(['worktree', 'add', worktree_path, branch], check=False)
        if worktree_result2.returncode != 0:
            print(
                f'[varic-runner] Error: could not create worktree: {worktree_result2.stderr.strip()}'
            )
            fail_log = attach_refusal or f'Could not create worktree: {worktree_result2.stderr}'
            if seed_diag:
                # Surface WHY the base ref was missing (seed guard refused/failed),
                # not just the downstream worktree fatal.
                fail_log = f'{seed_diag}\n{fail_log}'
            for jid in job_ids:
                ok = _post_with_retry(
                    f'{base_url}/api/devtools/runner/jobs/{jid}/complete/',
                    json={
                        'status': 'failed',
                        'error_kind': 'infra',
                        'error_message': _redact_secrets(_attach_mod.reason(fail_log))[:2000],
                    },
                    headers=headers,
                )
                if not ok:
                    print(
                        f'[varic-runner] ERROR: could not confirm completion for job {jid} after retries'
                    )
                _post_with_retry(
                    f'{base_url}/api/devtools/runner/jobs/{jid}/log/',
                    json={'log_text': fail_log},
                    headers=headers,
                    attempts=3,
                    base_timeout=30,
                )
            run_lock_file.close()
            return

    # Block git add -A from ever committing runner-injected artifacts into the customer's
    # PR. One call here covers this run worktree and every sub-worktree (shared common .git).
    _protect_worktree(worktree_path)

    # LOCAL delivery only: carry the user's ignored env files (.env / .env.local /
    # .env.<mode>.local) from their checkout into the worktree, so a build that needs the
    # app's own credentials can actually read them. See _materialise_local_env_files for
    # why this is not a hole in worktree isolation. Cloud is untouched: a server clone has
    # no such files, and its secrets ride the per-project env, not the build host's disk.
    if is_local_delivery:
        _materialise_local_env_files(REPO_ROOT, worktree_path)
    else:
        # CLOUD: no user checkout to copy from, so the project's configured env rides the
        # CLAIM and is written here. Without this, `app_env` reached preview only — the
        # preview worked, every run failed to authenticate, and nothing said why.
        _write_claim_app_env(worktree_path, data.get('app_env') or {})

    # Inject the per-project rulebook into the shared worktree scaffold (covers BOTH
    # orchestrator paths). _protect_worktree above already excludes CODEBASE_RULEBOOK.md
    # from every git add -A, so it can never land in the customer's PR.
    rulebook_export, responsive_profile = _fetch_rulebook(base_url, headers)
    _inject_rulebook(worktree_path, rulebook_export)

    # §7 screenshot rail: an extension envelope's crops → .varic/marks/ (never raises).
    _mark_assets_mod.prepare(worktree_path, ticket_ids, model_config['worker'], base_url, headers)

    run_db = _create_run_db(first_job_id) if RUN_DB == '1' else None

    child_env = {
        **os.environ,
        'DEVTOOLS_URL': base_url,
        'VARIC_RUNNER_TOKEN': token,
        'QWEN_ENABLED': os.environ.get('QWEN_ENABLED', '0'),
        # Tag qwen usage-log records (infra/scripts/qwen_code.py) so runner-originated
        # code-gen is distinguishable from Claude Code (agent-circus) usage.
        'QWEN_SOURCE': 'runner',
        # Disable ANSI color codes so journalctl shows plain text instead of [NB blob data]
        'NO_COLOR': '1',
        'TERM': 'dumb',
    }
    # Override Claude auth to the project's credential (llm path). The python path
    # threads it through _implement_batch → worker extra_env (concurrency-safe; never
    # via os.environ, which two parallel run cells would clobber). apply_claude_auth
    # picks OAuth-token (subscription) vs ANTHROPIC_API_KEY (api_key) per auth_mode.
    apply_claude_auth(child_env, creds)
    if run_db:
        child_env['POSTGRES_DB'] = run_db
        child_env['COMPOSE_PROJECT_NAME'] = f'varic-run{os.getenv("VARIC_TAG", "")}-{first_job_id}'

    # Background heartbeat so the server doesn't reap this job while the laptop
    # sleeps. `lease_lost` is set by the loop on a 409 (server reaper requeued the
    # batch) — run_chain checks it between ticket cells and stops starting new ones.
    stop_hb, lease_lost = _stop_mod.start_cell_threads(base_url, headers, job_ids, ticket_ids)

    if ORCHESTRATOR == 'python':
        # Python-dispatch path: Python orchestrates directly; workers run on the harness models.
        log_text = ''
        try:
            batch_result = _implement_batch(
                ticket_ids,
                worktree_path,
                branch,
                run_db,
                first_job_id,
                base_url,
                token,
                headers,
                anthropic_key=cred_anthropic_key,
                claude_creds=creds,
                model_config=model_config,
                rulebook_export=rulebook_export,
                responsive_profile=responsive_profile,
                job_ids=job_ids,
                reasoningbank_mode=reasoningbank_mode,
                stream_name=stream_name,
                claim_domain_tag=claim_domain_tag,
                knowledge_block=knowledge_block,
                plan_block=plan_block,
                lease_lost=lease_lost,
            )
        except Exception as exc:
            # An uncaught orchestration error must NOT wedge the run. Previously it escaped
            # to the fire-and-forget Future (silently dropped) and the stop_hb.set() below
            # never ran → the daemon heartbeat kept the lease alive forever → the server
            # reaper never requeued → the whole base-branch run hung permanently. Convert to
            # a clean 'failed' so the standard cleanup + completion below free the slot.
            log_text = _report_mod.print_and_capture_exc()  # stdout alone never leaves the box
            print(f'[varic-runner] Job {first_job_id} orchestration crashed: {exc!r}', flush=True)
            # Honest status: a crashed orchestration must not fail with a BLANK reason.
            _crash = ('infra', f'runner orchestration crashed: {exc!r}')
            batch_result = BatchResult(
                done=[], blocked=list(ticket_ids), errors=dict.fromkeys(ticket_ids, _crash)
            )
        finally:
            stop_hb.set()
        # In base-branch mode the branch accumulates commits across levels, so a
        # base..main count is not "did THIS claim do work" — use the batch result.
        # Per-job-branch mode keeps the commit-count guard (catches aborted runs).
        if use_base_branch:
            status = 'done' if batch_result.done else 'failed'
            commit_count = len(batch_result.done)
        else:
            commit_count = _branch_commit_count(original_branch, branch)
            ended = _stop_mod.only_interrupted(batch_result)  # commits kept, job not done
            status = _nochange.job_status(batch_result, commit_count, ended, first_job_id, branch)
        print(
            f'[varic-runner] Job {first_job_id} {status} '
            f'(done={batch_result.done}, blocked={batch_result.blocked}).'
        )
    else:
        # Legacy LLM path: single orchestrator session via RUN_COMMAND, on the harness writer.
        # Print mode (-p) runs claude headless/non-interactive — the correct mode for a
        # server runner. The interactive TUI hangs unpredictably under systemd (no real
        # TTY) and emits control-char output that journald renders as "[NB blob data]".
        # --output-format stream-json --verbose emits one JSON event per line (plain text,
        # readable in journalctl, streams naturally without needing unbuffer/PTY).
        prompt = RUN_COMMAND + ' ' + ' '.join(ticket_ids)
        log_text = ''
        # Same wedge guard as the python path: any exception must stop the heartbeat
        # (finally) and become a clean 'failed', never escape to the fire-and-forget
        # Future where it would be swallowed while the daemon heartbeat held the lease.
        try:
            res = _legacy_orchestrator_run(
                prompt,
                child_env,
                worktree_path,  # run from the isolated worktree
                creds,
                model_config['worker'],
            )
            rc = res.exit_code
            log_text = res.text

            # Claude exits 0 even when /run-tickets aborts early (e.g. Docker
            # down): a slash command can't control the process exit code. So rc
            # alone is not a reliable success signal — require that the run
            # actually produced commits on the branch before calling it done.
            commit_count = _branch_commit_count(original_branch, branch)
            status = 'done' if rc == 0 and commit_count > 0 else 'failed'

            if rc == 0 and commit_count == 0:
                print(
                    f'[varic-runner] Job {first_job_id} exited 0 but produced no '
                    f"commits on '{branch}' — treating as failed (likely an aborted run)."
                )

            print(
                f'[varic-runner] Job {first_job_id} {status} (exit code {rc}, {commit_count} commits).'
            )
        except Exception as exc:
            traceback.print_exc()
            print(f'[varic-runner] Job {first_job_id} legacy run crashed: {exc!r}', flush=True)
            status = 'failed'
        finally:
            stop_hb.set()

    # Belt-and-suspenders: .git/info/exclude cannot stop `git add -f` or a pre-tracked
    # file. Before we push, assert no runner-injected artifact is staged; unstage any that
    # slipped through. Last line of defense for the never-commit invariant.
    if status == 'done':
        _unstage_injected_artifacts(worktree_path)

    # Delivery (M5): the fork keys off github-creds-PRESENCE, not the local/cloud flag.
    #   has_github_creds → push + PR. This covers cloud (always has creds) AND a local
    #     project that opted into github creds (local + PR — the user's "control both
    #     ways"; the local branch already exists, so this ADDS a remote PR on top).
    #     Its branch is based on LOCAL refs (the user's local state) — intended for this
    #     advanced opt-in.
    #   no creds + cloud → M2 hard-FAIL: never silently lose work on the shared box.
    #   no creds + local → do nothing: the local branch already exists = success.
    has_github_creds = bool(cred_github_token and cred_github_repo)
    (
        status,
        delivery_notes,
        delivery_error,
        pr_url,
    ) = _delivery_mod.deliver_to_github(
        status=status,
        branch=branch,
        worktree_path=worktree_path,
        data=data,
        ticket_ids=ticket_ids,
        delivery_mode=delivery_mode,
        is_local_delivery=is_local_delivery,
        pr_base=pr_base,
        has_github_creds=has_github_creds,
        cred_github_token=cred_github_token,
        cred_github_repo=cred_github_repo,
        cred_default_branch=cred_default_branch,
        review_notes=batch_result.review_notes if ORCHESTRATOR == 'python' else None,
        nothing_to_deliver=ORCHESTRATOR == 'python' and status == 'done' and not commit_count,
    )

    # Stamp branch name on all tickets in the batch. Option B: fire in BOTH cloud and
    # local mode (regardless of push) so the control plane learns the branch name via the
    # same contract call in either mode.
    if status == 'done':
        for tid in ticket_ids:
            try:
                requests.patch(
                    f'{base_url}/api/devtools/runner/tickets/{tid}/',
                    json={'runner_branch': branch},
                    headers=headers,
                    timeout=10,
                )
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
                print(f'[varic-runner] Warning: could not stamp branch on ticket {tid}')

    # Drop the per-run DB and refresh the template so it tracks main.
    if run_db:
        _drop_run_db(first_job_id)
        _refresh_template_db()

    # Clean up the run worktree now that push/PR are done.
    _git(['worktree', 'remove', worktree_path, '--force'], check=False)
    _git(['worktree', 'prune'], check=False)

    # Release the per-run lock.
    run_lock_file.close()

    # Post completion for all jobs in the batch. Each job sends its OWN ticket's
    # captured transcript. job_ids[i] and ticket_ids[i] are positionally aligned
    # (both built from the same claim payload), so job i owns ticket_ids[i].
    # Python path: per-ticket logs from BatchResult.logs. Legacy path: no per-ticket
    # capture, so fall back to the single orchestrator log on the first job only.
    python_logs = batch_result.logs if ORCHESTRATOR == 'python' else {}
    # ReasoningBank provenance: lesson ids each ticket's worker recalled (python path only).
    recalled = batch_result.recalled if ORCHESTRATOR == 'python' else {}
    # §4 outcome channel: per-mark results for an extension envelope ([] otherwise;
    # collect never raises — a failed collection completes without mark_results).
    mark_results = _mark_results_mod.collect(
        original_branch, branch, ticket_ids, python_logs, log_text
    )

    # Phase 1 — completion (must succeed). Tiny, verified, retried payload: no
    # log_text. A wedged/slow completion POST stalls the in_flight gate and the
    # whole queue, so this is the only call we insist on confirming (2xx).
    # Structured failure reason for the completion payload: the delivery error wins
    _report_mod.report_jobs(
        job_ids=job_ids,
        ticket_ids=ticket_ids,
        status=status,
        batch_result=batch_result,
        delivery_error=delivery_error,
        delivery_notes=delivery_notes,
        pr_url=pr_url,
        recalled=recalled,
        log_text=log_text,
        python_logs=python_logs,
        base_url=base_url,
        headers=headers,
        mark_results=mark_results,
    )

    print('[varic-runner] Batch done.')


def start(token: str, base_url: str, max_concurrency: int = 1) -> None:
    """Every lane, forever — a session that never exits on its own."""
    _session_mod.run_session(token, base_url, max_concurrency)


def _lanes(value: str) -> frozenset:
    lanes = frozenset(v.strip() for v in value.split(',') if v.strip())
    if not lanes or lanes - _session_mod.LANES:
        raise argparse.ArgumentTypeError(f'lanes must be from {sorted(_session_mod.LANES)}')
    return lanes


def cli() -> None:
    _creds.drop_operator_keys(os.environ, _VENDOR_AGENT_ENV)
    parser = argparse.ArgumentParser(
        prog='varic-runner',
        description=(
            'varic local job runner. Install once globally with pip install -e ./runner. '
            "Run one instance per project from that project's repo folder — "
            'each project has its own unique runner token.'
        ),
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        '--token',
        type=str,
        default=None,
        help='Runner authentication token. Falls back to VARIC_RUNNER_TOKEN env var.',
    )
    common.add_argument(
        '--base-url',
        type=str,
        default='http://localhost:8000',
        help='Base URL of the varic backend (default: http://localhost:8000).',
    )
    common.add_argument(
        '--max-concurrency', type=int, default=1, help='Max parallel run cells (default: 1).'
    )
    subparsers = parser.add_subparsers(dest='command')
    subparsers.add_parser('start', parents=[common], help='Start the polling runner loop.')
    session = subparsers.add_parser(
        'session', parents=[common], help='Serve chosen lanes; optionally exit once idle.'
    )
    session.add_argument(
        '--lanes',
        type=_lanes,
        default=_lanes(_runner_env('SESSION_LANES') or 'tickets,scan,merge'),
        help='Comma list of tickets,scan,merge (default: all; env VARIC_SESSION_LANES).',
    )
    session.add_argument(
        '--exit-when-idle',
        type=int,
        default=int(_runner_env('EXIT_WHEN_IDLE') or 0) or None,
        metavar='SECONDS',
        help='Exit 0 after this long with nothing in flight (env VARIC_EXIT_WHEN_IDLE).',
    )

    args = parser.parse_args()
    _seam_module('proctree').install()  # what this process starts ends when it does
    if args.command not in ('start', 'session'):
        parser.print_help()
        sys.exit(0)

    token = args.token or _runner_env('RUNNER_TOKEN')
    if not token:
        print(
            'Error: no token provided. Pass --token <token> or set the '
            'VARIC_RUNNER_TOKEN environment variable.'
        )
        sys.exit(1)

    if args.command == 'session':
        sys.exit(
            _session_mod.run_session(
                token, args.base_url, args.max_concurrency, args.lanes, args.exit_when_idle
            )
        )
    start(token=token, base_url=args.base_url, max_concurrency=args.max_concurrency)


# ─── Sibling modules (the domains lifted out of this file) ───────────────────
#
# main.py stays the namespace of record. Every name lifted into a sibling is bound
# back here, so `runner.main.<name>` resolves exactly as it did when the definition
# lived in this file — for importers, for `python -m runner.main`, and for the tests
# that patch these attributes. Loaded through _seam_module for the same single-identity
# reason the runtime adapters are.

# Delivery (push + PR) lifted out of _run_cell; reached through the seam for the same
# single-identity reason as the rest.
_attach_mod = _seam_module('attach')
_report_mod = _seam_module('report')
_delivery_mod = _seam_module('delivery')
_mark_results_mod = _seam_module('mark_results')  # §4 outcome channel (plan EVIDENCE_THROUGH)
_mark_assets_mod = _seam_module('mark_assets')  # §7 screenshot rail

# `run_chain` and the frame it used to close over, lifted out of `_implement_batch`. It was
# 658 lines nested inside an 870-line function, which made it unreachable from a test by
# construction; `chaincontext` is the two objects that replaced its 35 captured names.
_chaincontext_mod = _seam_module('chaincontext')
BatchConfig = _chaincontext_mod.BatchConfig
SharedState = _chaincontext_mod.SharedState
capture_lessons_for = _chaincontext_mod.capture_lessons_for
packs_for = _chaincontext_mod.packs_for
record_metric = _chaincontext_mod.record_metric

_chainsteps_mod = _seam_module('chainsteps')
land_ticket = _chainsteps_mod.land_ticket
prepare_ticket_workspace = _chainsteps_mod.prepare_ticket_workspace
recall_lessons = _chainsteps_mod.recall_lessons
review_passes = _chainsteps_mod.review_passes

_chain_mod = _seam_module('chain')
run_chain = _chain_mod.run_chain

_fastpath_mod = _seam_module('fastpath')
_COMPLEX_SIGNALS = _fastpath_mod._COMPLEX_SIGNALS
_apply_fast_path_ops = _fastpath_mod._apply_fast_path_ops
_fast_path_prompt = _fastpath_mod._fast_path_prompt
_parse_fast_path_ops = _fastpath_mod._parse_fast_path_ops
_route_ticket = _fastpath_mod._route_ticket
_run_fast_path = _fastpath_mod._run_fast_path
_strip_code_fence = _fastpath_mod._strip_code_fence

_gates_mod = _seam_module('gates')
_DEFAULT_BREAKPOINTS = _gates_mod._DEFAULT_BREAKPOINTS
_RESPONSIVE_VIEWPORT_WIDTHS = _gates_mod._RESPONSIVE_VIEWPORT_WIDTHS
_SPAHandler = _gates_mod._SPAHandler
_build_gate_baselined = _gates_mod._build_gate_baselined
_find_build_output = _gates_mod._find_build_output
_grep = _gates_mod._grep
_idiom_conformance_fails = _gates_mod._idiom_conformance_fails
_overflows = _gates_mod._overflows
_responsive_breakpoints = _gates_mod._responsive_breakpoints
_run_frontend_build = _gates_mod._run_frontend_build
_run_tsc = _gates_mod._run_tsc
_build_gate = _gates_mod._build_gate
_serve_dir = _gates_mod._serve_dir
_verify_ticket = _gates_mod._verify_ticket
check_idiom_conformance = _gates_mod.check_idiom_conformance
format_conformance_violation = _gates_mod.format_conformance_violation
ticket_requests_responsive_method = _gates_mod.ticket_requests_responsive_method

_lessons_mod = _seam_module('lessons')
_DOMAIN_BUCKETS = _lessons_mod._DOMAIN_BUCKETS
_DOMAIN_MIXED_SHARE = _lessons_mod._DOMAIN_MIXED_SHARE
_LESSON_PATH_PREFIXES = _lessons_mod._LESSON_PATH_PREFIXES
_LESSON_STOPWORDS = _lessons_mod._LESSON_STOPWORDS
_SLUG_RE = _lessons_mod._SLUG_RE
_distill_lessons = _lessons_mod._distill_lessons
_domain_tag = _lessons_mod._domain_tag
_fetch_lessons = _lessons_mod._fetch_lessons
_lesson_distill_model = _lessons_mod._lesson_distill_model
_slug = _lessons_mod._slug
_ticket_path_hints = _lessons_mod._ticket_path_hints
_ticket_tag_hints = _lessons_mod._ticket_tag_hints

_mergecell_mod = _seam_module('mergecell')
_cloud_ship_push = _mergecell_mod._cloud_ship_push
_poll_and_dispatch_merge_op = _mergecell_mod._poll_and_dispatch_merge_op
_post_merge_op_result = _mergecell_mod._post_merge_op_result
_run_merge_op_cell = _mergecell_mod._run_merge_op_cell
_ship_pull_request = _mergecell_mod._ship_pull_request

_mergeops_mod = _seam_module('mergeops')
MERGE_POLL_INTERVAL = _mergeops_mod.MERGE_POLL_INTERVAL
_attach_user_branch_worktree = _mergeops_mod._attach_user_branch_worktree
_branch_checked_out = _mergeops_mod._branch_checked_out
_claude_resolve_file = _mergeops_mod._claude_resolve_file
_git_ship_branch = _mergeops_mod._git_ship_branch
_git_sync_branch = _mergeops_mod._git_sync_branch
_managed_worktree_dir = _mergeops_mod._managed_worktree_dir
_parse_claude_resolution = _mergeops_mod._parse_claude_resolution
no_model_resolution = _mergeops_mod.no_model_resolution
_resolve_default_target = _mergeops_mod._resolve_default_target


_review_mod = _seam_module('review')
PreMapHandoff = _review_mod.PreMapHandoff
_architect_review = _review_mod._architect_review
_bughunter_review = _review_mod._bughunter_review
_assistant_text_from_stream_json = _review_mod._assistant_text_from_stream_json
_coerce_handoff = _review_mod._coerce_handoff
_handoff_has_content = _review_mod._handoff_has_content
_parse_premap_handoff = _review_mod._parse_premap_handoff
_sherlock_premap = _review_mod._sherlock_premap
assistant_text_for = _review_mod.assistant_text_for
render_premap_handoff = _review_mod.render_premap_handoff

_own_server_mod = _seam_module('own_server')
_ticket_paths_mod = _seam_module('ticket_paths')
_resolve_ticket_paths = _ticket_paths_mod.resolve

_marker_mod = _seam_module('runtime.marker')
_extract_marker_json = _marker_mod.extract_marker_json

_scan_mod = _seam_module('scan')
SCAN_POLL_INTERVAL = _scan_mod.SCAN_POLL_INTERVAL
_SCAN_SECTIONS = _scan_mod._SCAN_SECTIONS
_build_scan_prompt = _scan_mod._build_scan_prompt
_parse_scan_markdown = _scan_mod._parse_scan_markdown
_poll_and_dispatch_scan = _scan_mod._poll_and_dispatch_scan
_run_scan_cell = _scan_mod._run_scan_cell
_scan_assistant_text = _scan_mod._scan_assistant_text
_scan_heartbeat_loop = _scan_mod._scan_heartbeat_loop

_session_mod = _seam_module('session_mode')


if __name__ == '__main__':
    cli()
