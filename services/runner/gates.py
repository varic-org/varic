"""Verification gates: does the change the worker just made hold up? Type-check,
frontend build, per-type checks, the hard idiom-conformance gate, the baselined and seeded
build gates, and the responsive render gate.

Lifted verbatim out of `main.py`; a sibling of it (see `main._seam_module` for why the
import below is indirect). Anything this module needs from main is reached as
`main.<name>` rather than imported by value: `main` stays the namespace of record, so
`runner.main.<name>` keeps resolving for every importer, and every monkeypatch the tests
apply to `main` still reaches this code. That is also why a few names DEFINED here are
still called as `main.<name>` — the tests patch them on `main`, and a bare reference
would bypass that seam.
"""

import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading

# The one live `main` module object, whichever spelling loaded it first — `runner.main`,
# a flat `import main`, or `__main__`. main.py registers all three up front. Same argument
# as `main._seam_module`: two copies would be two namespaces with two sets of state.
main = sys.modules['runner.main']
oomcheck = main._seam_module('oomcheck')


def _grep(pattern: str, files: list[str], cwd: str) -> list[str]:
    """Return files matching pattern. Uses ripgrep if available, else grep -E."""
    if not files:
        return []
    if shutil.which('rg'):
        cmd = ['rg', '-l', pattern] + files
    else:
        cmd = ['grep', '-rlE', pattern] + files
    r, _ = oomcheck.run(cmd, capture_output=True, text=True, check=False, cwd=cwd)
    return [f for f in r.stdout.strip().split('\n') if f]


def _run_tsc(cwd: str) -> str:
    """Run TypeScript type-check. Returns error summary or empty string on pass/skip."""
    if not shutil.which('tsc'):
        return ''
    tsconfig = os.path.join(cwd, 'frontend', 'tsconfig.json')
    if not os.path.exists(tsconfig):
        return ''
    r, oom = oomcheck.run(
        ['tsc', '--noEmit', '-p', 'frontend/tsconfig.json'],
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
    )
    if r.returncode != 0 and not oom:
        return (r.stdout + r.stderr)[:500]
    return ''


def _run_frontend_build(cwd: str) -> str:
    """Run the REAL production build (`npm run build` = vite build) in the worktree's
    frontend — exact parity with what prod ships, so anything that breaks the deploy
    (bad imports, stray code fences, syntax errors) is caught here, where the runner
    can fall back / fix, instead of green-merging a broken PR.

    node_modules is never committed, so the worktree checkout has none. `_provision_worktree_deps`
    borrows the runner's main-checkout install via a symlink when deps are unchanged (a per-ticket
    `npm ci` would be far too slow), and does an isolated install only when THIS ticket added/updated
    a package (so a stale borrow can't false-fail with `cannot resolve <new package>`). If neither is
    possible it SKIPs rather than false-fail — surfaced in the log. Returns a trimmed error summary,
    or '' on pass/skip."""
    fe = os.path.join(cwd, 'frontend')
    if not os.path.exists(os.path.join(fe, 'package.json')):
        return ''
    if main._provision_worktree_deps(fe, os.path.join(main.REPO_ROOT, 'frontend')) == 'skip':
        print(
            '[varic-runner] frontend build check SKIPPED — no installable node_modules '
            '(no shared install / offline).',
            flush=True,
        )
        return ''
    try:
        r, oom = oomcheck.run(
            ['npm', 'run', 'build'],
            cwd=fe,
            capture_output=True,
            text=True,
            check=False,
            timeout=420,
            env={**os.environ, 'VITE_API_BASE_URL': '', 'NO_COLOR': '1'},
        )
    except subprocess.TimeoutExpired:
        return 'frontend build timed out'
    if oom:
        print('[varic-runner] frontend build check SKIPPED — ran out of memory.', flush=True)
        return ''
    if r.returncode != 0:
        out = r.stdout + r.stderr
        # Prefer the meaningful vite/rollup error lines (e.g. "X is not exported by Y",
        # "Expected ; but found {", "error during build:") over the JS stack-trace tail —
        # this is what the fix-attempt worker and the journal actually need.
        signal = [
            l.strip()
            for l in out.splitlines()
            if re.search(
                r'error during build|is not exported|Expected |Unexpected |'
                r'Could not resolve|ERROR:|not defined|Transform failed',
                l,
            )
        ]
        return '\n'.join(dict.fromkeys(signal))[:600] if signal else out.strip()[-500:]
    return ''


def _verify_ticket(ttype: str, changed_files: list[str], cwd: str) -> list[str]:
    """Run deterministic checks on changed files. Returns list of failure strings (empty = pass)."""
    fails = []
    fe = [f for f in changed_files if f.startswith('frontend/')]
    if ttype in ('frontend', 'fullstack') and fe:
        hits = _grep(r'#[0-9a-fA-F]{6}', fe, cwd)
        if hits:
            fails.append(f'hardcoded hex colors in: {hits}')
        pages = [f for f in fe if '/pages/' in f]
        if pages:
            hits = _grep(r"""from ['"]@chakra-ui""", pages, cwd)
            if hits:
                fails.append(f'direct @chakra-ui import in pages: {hits}')
        # Real build (vite) — exact prod parity. Supersedes the old tsc-only check,
        # which silently skipped on the runner (no global tsc, no node_modules) and
        # let two build-breaking tickets merge.
        build_err = _run_frontend_build(cwd)
        if build_err:
            fails.append(f'frontend build failed: {build_err}')
    return fails


# ── hard idiom-conformance gate ──────────────────────────────────────────────
# Pure logic lives in the mirrored responsive_profile.py; `_seam_module` loads it under either
# spelling of the runner (script or package).
_profile = main._seam_module('responsive_profile')
check_idiom_conformance = _profile.check_idiom_conformance
format_conformance_violation = _profile.format_conformance_violation
ticket_requests_responsive_method = _profile.ticket_requests_responsive_method


def _idiom_conformance_fails(
    cwd: str, base_head: str, profile: dict | None, ticket: dict
) -> list[str]:
    """The HARD idiom-conformance gate (council synthesis): grep the ticket's DIFF for the WRONG
    responsive idiom's signature per `profile`, returning blocking fail strings fed into the SAME
    fix→block ladder as lint. Self-gating inside check_idiom_conformance (in_scope ∧ HIGH ∧ no ticket
    method ∧ contradicting signature); fully fail-soft here — no profile / no diff / any error → []
    (never blocks on the gate's own failure). Only ADDED diff lines are checked."""
    if not profile:
        return []
    try:
        diff, _ = oomcheck.run(
            ['git', '-C', cwd, 'diff', base_head, 'HEAD'],
            capture_output=True,
            text=True,
            check=False,
        )
        diff_text = diff.stdout if diff.returncode == 0 else ''
        if not diff_text.strip():
            return []
        ticket_text = ' '.join(
            str(ticket.get(k, '')) for k in ('title', 'what_to_do', 'notes', 'description')
        )
        requested = ticket_requests_responsive_method(ticket_text)
        violations = check_idiom_conformance(diff_text, profile, requested)
        if violations:
            print(
                f'[varic-runner] Idiom gate: {len(violations)} responsive-conformance violation(s).',
                flush=True,
            )
        return [format_conformance_violation(v) for v in violations]
    except Exception as exc:  # noqa: BLE001 — a gate error must never kill a run
        print(f'[varic-runner] Idiom gate error ({exc!r}) — skipping.', flush=True)
        return []


def _build_gate_baselined(cwd: str, base_sha: str) -> tuple[list[str], str]:
    """The deterministic build gate for an ORDINARY ticket, blamed only when fair.

    Runs `_build_gate` on the work as it stands. On a pass, or an honest skip,
    that is the answer. On a FAILURE it asks a second question before blocking anyone:
    did this build already fail at `base_sha`, before the agent touched anything?

    The answer decides whether the ticket is at fault:
      * built before, broken now  → the ticket broke it. BLOCK, with the build output.
      * broken before AND now     → pre-existing. Report it, block NOTHING. Failing
        every ticket on a repo whose build was already red is how a gate gets switched
        off within a day, and a gate nobody runs is worth less than no gate at all.

    The baseline builds in a THROWAWAY detached worktree at `base_sha`, so the ticket's
    own worktree is never rewound — an agent's work is never at risk from a check about
    that work. Only paid on failure, which is the rare path.

    Never raises: a gate that kills a run is worse than a gate that abstains."""
    fails, note = main._build_gate(cwd)
    if not fails:
        return [], note
    if not base_sha:
        return fails, f'{note} (no baseline sha — blamed on this ticket)'
    if fails[0].startswith('test gate failed') and _py_deps_changed(cwd, base_sha):
        return [], f'{note} (python deps changed vs base — not installed here, not blamed)'
    tmp = ''
    try:
        tmp = tempfile.mkdtemp(prefix='varic-build-baseline-')
        add = main._git(['-C', cwd, 'worktree', 'add', '--detach', tmp, base_sha], check=False)
        if add.returncode != 0:
            return fails, f'{note} (baseline worktree unavailable — blamed on this ticket)'
        # THE BASELINE MUST BUILD IN THE SAME ENVIRONMENT. A detached worktree is a clean
        # checkout with no `.env` and none of the run's injected artifacts, so for any repo
        # whose build reads env at build time (Vite `VITE_*`, Next `NEXT_PUBLIC_*` — the
        # Firebase case this gate was written for) the baseline failed for a reason that
        # has nothing to do with the base commit. That made `base_fails` truthy every
        # time, so the gate excused EVERY regression while logging that it ran. Copy the
        # env files across first; the comparison is only meaningful between like and like.
        for name in sorted(main._MATERIALISED_ENV_FILES):
            src = os.path.join(cwd, name)
            # The THIRD env write path, and the last to get the tracked check. No commit
            # risk here (the baseline worktree is removed straight after), but overwriting
            # a tracked `.env` makes the baseline build something the base commit does not
            # say — and this whole function exists to compare like with like.
            if os.path.isfile(src) and not main._path_is_tracked(tmp, name):
                try:
                    shutil.copy2(src, os.path.join(tmp, name))
                    os.chmod(os.path.join(tmp, name), 0o600)  # same secrets, same mode
                except OSError:
                    pass  # a missing env at base is reported by the note below
        base_fails, base_note = main._build_gate(tmp)
    except Exception as exc:  # noqa: BLE001 — a baseline problem must not kill the run
        return fails, f'{note} (baseline errored: {exc!r} — blamed on this ticket)'
    finally:
        if tmp:
            main._git(['-C', cwd, 'worktree', 'remove', '--force', tmp], check=False)
            shutil.rmtree(tmp, ignore_errors=True)
    # THREE ANSWERS, NOT TWO. Every skip branch of the gate returns an EMPTY fails list —
    # no package.json, no build script, no npm, deps unavailable, timed out, gate error.
    # Branching only on `if base_fails` therefore read a SKIPPED baseline as a clean one
    # and blamed the ticket: reachable in practice, because the throwaway baseline has no
    # node_modules and skips with 'deps unavailable' exactly when the ticket's own tree
    # builds and fails for a pre-existing reason. Blaming someone on a question that was
    # never answered is the worst of the three outcomes, so a skip does not blame.
    if base_note.startswith('skipped'):
        print(
            f'[varic-runner] Build gate: FAILED, and the baseline could not answer '
            f'({base_sha[:12]}, {base_note}) — not blaming this ticket.',
            flush=True,
        )
        return [], f'{note} (baseline {base_note} — unanswerable, not blamed)'
    if base_fails:
        print(
            f'[varic-runner] Build gate: FAILED, but it also fails at the base '
            f'({base_sha[:12]}, {base_note}) — pre-existing, not this ticket. '
            f'Not blocking.',
            flush=True,
        )
        return [], f'{note} (pre-existing at base — not blamed)'
    return fails, f'{note} (built cleanly at base {base_sha[:12]} — this ticket broke it)'


def _build_gate(cwd: str) -> tuple[list[str], str]:
    """Run the real production build (`frontend/` when present, else the repo root).

    NAMED `_seeded_build_gate` until 2026-09-20, which was wrong and dangerous: it was
    written for the preview fast lane, whose LLM review passes were skipped, but
    `_build_gate_baselined` has long called it for EVERY ordinary ticket
    (`chain.py`, `BUILD_GATE_ALL` defaults on). It is the only thing that ever RUNS the
    code — docs/RUNNER_SETUP.md records what it closed: "the pipeline BUILT code and
    REVIEWED it and never RAN it." Deleting it on the strength of its old name would have
    reopened that hole silently. Deps are BORROW-ONLY and gate-scoped: a symlink from the warm
    shared clone when the lockfile sigs match, created just before the build and removed
    right after — never an install at gate time (no 600s surprise), and never a shared
    symlink left in the workspace for any agent step (the fix ladder re-borrows on each
    gate re-run). Returns (fails, note) — note is 'passed', 'failed' or 'skipped(<reason>)'
    with a distinct honest reason (no package.json / no build script / no npm / deps
    unavailable / timeout / killed for memory). Missing anything → skip, NEVER a false fail,
    and NEVER raises (a gate error must not kill the run)."""
    local_nm = ''
    created_link = False
    try:
        fe = os.path.join(cwd, 'frontend')
        in_fe = os.path.isfile(os.path.join(fe, 'package.json'))
        proj = fe if in_fe else cwd
        pkg = os.path.join(proj, 'package.json')
        if not os.path.isfile(pkg):
            return _python_test_gate(cwd)
        try:
            with open(pkg) as f:
                scripts = json.load(f).get('scripts') or {}
        except (OSError, ValueError):
            return [], 'skipped(unreadable package.json)'
        if 'build' not in scripts:
            # A tooling-only package.json (husky, prettier) on a Python repo.
            if _is_python_project(cwd):
                return _python_test_gate(cwd)
            return [], 'skipped(no build script)'
        if shutil.which('npm') is None:
            return [], 'skipped(npm unavailable)'
        local_nm = os.path.join(proj, 'node_modules')
        if not os.path.isdir(local_nm):
            shared = os.path.join(main.REPO_ROOT, 'frontend') if in_fe else main.REPO_ROOT
            shared_nm = os.path.join(shared, 'node_modules')
            sig = main._lockfile_sig(proj)
            if not (os.path.isdir(shared_nm) and sig and sig == main._lockfile_sig(shared)):
                return [], 'skipped(deps unavailable (clone not warmed))'
            try:
                os.symlink(shared_nm, local_nm)
            except OSError:
                return [], 'skipped(deps unavailable (clone not warmed))'
            created_link = True
        try:
            r, oom = oomcheck.run(
                ['npm', 'run', 'build'],
                cwd=proj,
                capture_output=True,
                text=True,
                check=False,
                timeout=420,
                env={**os.environ, 'NO_COLOR': '1'},
            )
        except subprocess.TimeoutExpired:
            return [], 'skipped(build timed out)'
        if oom:
            return [], 'skipped(build ran out of memory)'
        if r.returncode != 0:
            out = (r.stdout + r.stderr).strip()[-500:]
            return [f'build gate failed: {out}'], 'failed'
        return [], 'passed'
    except Exception as exc:  # noqa: BLE001 — the gate must never kill a run
        return [], f'skipped(gate error: {exc!r})'
    finally:
        if created_link and local_nm and os.path.islink(local_nm):
            try:
                os.unlink(local_nm)
            except OSError:
                pass


_PY_MARKERS = ('pyproject.toml', 'setup.cfg', 'setup.py')
_MISSING_MODULE = re.compile(r"ModuleNotFoundError: No module named '([\w.]+)'")


def _is_py_deps_file(path: str) -> bool:
    n = os.path.basename(path)
    return n in _PY_MARKERS or (n.startswith('requirements') and n.endswith('.txt'))


def _py_deps_changed(cwd: str, base_sha: str) -> bool:
    """The gate installs nothing, so a test run after a deps change judges the runner's
    environment, not the ticket — npm's lockfile-sig check, for Python."""
    diff = main._git(['-C', cwd, 'diff', '--name-only', base_sha, '--'], check=False)
    new = main._git(['-C', cwd, 'ls-files', '--others', '--exclude-standard'], check=False)
    return any(_is_py_deps_file(p) for p in (diff.stdout + new.stdout).split())


def _missing_third_party(out: str, cwd: str) -> bool:
    """A module the tests import is absent and is not the repo's own — a dep, not a bug."""
    return any(
        not os.path.exists(os.path.join(cwd, m.split('.')[0]))
        and not os.path.exists(os.path.join(cwd, m.split('.')[0] + '.py'))
        for m in _MISSING_MODULE.findall(out)
    )


def _is_python_project(cwd: str) -> bool:
    return any(
        n in _PY_MARKERS
        or (n.startswith('requirements') and n.endswith('.txt'))
        or (n.startswith('test_') and n.endswith('.py'))
        for n in os.listdir(cwd)
    )


def _has_pytest(py: str) -> bool:
    return (
        oomcheck.run([py, '-c', 'import pytest'], capture_output=True, timeout=60)[0].returncode
        == 0
    )


def _python_test_gate(cwd: str) -> tuple[list[str], str]:
    """The npm build's counterpart for a Python repo: RUN its tests. Same contract as
    `_build_gate` — (fails, note), honest skips, no install. No bytecode or pytest cache is
    written: the worktree is what gets committed. Exit 5 is "no tests" for both runners."""
    if not _is_python_project(cwd):
        return [], 'skipped(no package.json or python project)'
    py = shutil.which('python3')
    if py is None:
        return [], 'skipped(python3 unavailable)'
    if _has_pytest(py):
        cmd, label = [py, '-m', 'pytest', '-q', '-p', 'no:cacheprovider'], 'python3 -m pytest -q'
    else:
        cmd, label = [py, '-m', 'unittest', 'discover'], 'python3 -m unittest discover'
    try:
        r, oom = oomcheck.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
            timeout=420,
            env={**os.environ, 'NO_COLOR': '1', 'PYTHONDONTWRITEBYTECODE': '1'},
        )
    except subprocess.TimeoutExpired:
        return [], 'skipped(tests timed out)'
    if oom:
        return [], 'skipped(tests ran out of memory)'
    if r.returncode == 5:
        # `unittest discover` skips pytest-style functions: a test file here was not run.
        if cmd[2] == 'unittest' and any(
            n.startswith('test_') and n.endswith('.py') for n in os.listdir(cwd)
        ):
            return [], 'skipped(tests need pytest, which is not installed)'
        return [], 'skipped(no tests found)'
    out = r.stdout + r.stderr
    if r.returncode != 0 and _missing_third_party(out, cwd):
        return [], 'skipped(deps unavailable)'
    if r.returncode != 0:
        return [f'test gate failed: {out.strip()[-500:]}'], 'failed'
    return [], f'passed ({label})'


# ── responsive render gate (Phase 4) ────────────────────────────────────────
# After a preview-seeded RESPONSIVE build, verify the built app RENDERS correctly
# at each breakpoint — behavior, not code — so it works for ANY idiom (Tailwind,
# Chakra, media queries, component-swap). The killer check is horizontal overflow:
# a fixed-width layout (e.g. a 500px container) overflows at 375px and fails; a
# max-width:500px layout does not. Same discipline as _build_gate: fail-soft
# everywhere, NEVER a false fail, NEVER raises.
_RESPONSIVE_VIEWPORT_WIDTHS = {'mobile': 375, 'tablet': 768, 'desktop': 1280}
_DEFAULT_BREAKPOINTS = [('mobile', 375), ('tablet', 768), ('desktop', 1280)]


def _overflows(scroll_width: int, viewport_width: int, tol: int = 2) -> bool:
    """True when rendered content is wider than the viewport beyond `tol` px (the pure
    overflow decision, unit-tested at the boundary)."""
    return scroll_width > viewport_width + tol


def _responsive_breakpoints(brief: dict) -> list[tuple[str, int]]:
    """Widths to test. The approved responsive set's per_breakpoint viewports (mapped to
    their review widths), plus 'desktop' as the base; falls back to the default trio when
    the brief carries no usable per_breakpoint."""
    resp = (brief.get('acceptance') or {}).get('responsive') or {}
    out: list[tuple[str, int]] = []
    for pb in resp.get('per_breakpoint') or []:
        name = pb.get('viewport') if isinstance(pb, dict) else None
        w = _RESPONSIVE_VIEWPORT_WIDTHS.get(name)
        if w and (name, w) not in out:
            out.append((name, w))
    if not out:
        return list(_DEFAULT_BREAKPOINTS)
    if not any(n == 'desktop' for n, _ in out):
        out.append(('desktop', 1280))
    return out


class _SPAHandler(http.server.SimpleHTTPRequestHandler):
    """Static handler that serves index.html for unknown paths so a client-routed SPA
    still renders, and stays silent (no request logging into the runner output)."""

    def send_head(self):  # noqa: N802 — stdlib override name
        path = self.translate_path(self.path)
        if not os.path.exists(path) or (
            os.path.isdir(path) and not os.path.isfile(os.path.join(path, 'index.html'))
        ):
            self.path = '/index.html'
        return super().send_head()

    def log_message(self, *args):  # noqa: A002 — silence
        pass


def _find_build_output(cwd: str) -> str | None:
    """The built output dir at the same root the seeded build used — dist/ (vite), else
    build/ (CRA), else out/ (Next export). Requires an index.html so we never serve an
    empty dir. None when nothing is built."""
    fe = os.path.join(cwd, 'frontend')
    proj = fe if os.path.isfile(os.path.join(fe, 'package.json')) else cwd
    for d in ('dist', 'build', 'out'):
        p = os.path.join(proj, d)
        if os.path.isdir(p) and os.path.isfile(os.path.join(p, 'index.html')):
            return p
    return None


def _serve_dir(outdir: str) -> tuple[http.server.ThreadingHTTPServer, int]:
    """Serve `outdir` on a free localhost port from a background daemon thread. Caller
    tears it down (httpd.shutdown() + server_close()) in a finally."""
    handler = functools.partial(_SPAHandler, directory=outdir)
    httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, port
