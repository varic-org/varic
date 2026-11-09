"""Shared boot kernel (docs/CAGE_DESIGN.md §1.2).

Reused by both the inline executor (runs on the host) and the in-cage entrypoint
(runs inside the container): detect the dev command, install, boot the dev server and
say honestly whether it came up. Imports NOTHING from the orchestrator service — the
orchestrator ships in the desktop .dmg, a separate deploy unit that cannot import this
backend package.

The dev-cmd detection and the `BootServer` teardown mechanics were ported from the
orchestrator's `preview.py` / `preview_boot.py`, both of which are gone; this module is
now the only copy. Preview itself is gone too (2026-09-20), and so is the cloud setup task
that borrowed `classify_install_failure` from here (2026-09-25). What still runs through
this module is `cage_entrypoint`, which is the in-container half of the cage and calls
`run_install_phase` / `run_capture_phase` directly. What ALSO lived here and is gone is the RENDERING half — the
screenshot + computed-style DOM walk that fed the design twin (`capture.py`, on
`preview_core`). Phase 2 still boots the app and proves it answers, which is what the §8
basket metric and hard-gate checks 4/7 count; it no longer reads the page.
"""

import json
import os
import shlex
import signal
import subprocess
import threading
import time
from collections import deque
from subprocess import DEVNULL  # noqa: F401 — kept for callers/tests
from urllib.request import urlopen

PORT = 5291  # fixed cage dev-server port (matches scrubbed_env.CAGE_PORT)
_OUTPUT_RING_LINES = 200  # bounded dev-server output ring — evidence for honest boot failures

# best_error_line signatures (ported from orchestrator preview_boot.DevServer): boilerplate
# is checked first (skip), signatures second (surface). Summary labels (Tasks:/Failed:/Cached:)
# match as line PREFIXES only — a bare 'failed:' substring would swallow real errors like
# 'Module build failed: SyntaxError'. ANYCASE signatures match on the lowercased line; CASED
# match exactly (EADDRINUSE / EADDRNOTAVAIL / MODULE_NOT_FOUND are always uppercase in node
# output; bare lowercase 'invalid' would over-match prose). warn-prefixed lines never qualify —
# Next's 'warn - Invalid next.config.js options detected' must not outrank the crash.
_ERROR_BOILERPLATE_SUBSTR = (
    'run failed',
    'command finished with error',
    'command exited',
    'npm error',
    'elifecycle',
    'exit status',
)
_ERROR_BOILERPLATE_PREFIX = ('tasks:', 'failed:', 'cached:')
_ERROR_WARN_PREFIX = ('warn', '- warn', '⚠')
_ERROR_SIGNS_ANYCASE = ('error:', '⨯', 'command not found', 'cannot find')
_ERROR_SIGNS_CASED = ('EADDRINUSE', 'EADDRNOTAVAIL', 'MODULE_NOT_FOUND', 'Invalid')


def detect_dev_cmd(repo_path: str, override: str | None, port: int = PORT) -> list[str] | None:
    """The dev-server command. Per-project override wins (shlex-parsed so quoted args
    survive). Else auto-detect from package.json: vite/next get explicit port flags,
    other stacks get a bare `npm run <script>` and rely on the injected PORT env."""
    override = (override or '').strip()
    if override:
        try:
            parsed = shlex.split(override)
        except ValueError:
            parsed = []
        if parsed:
            return parsed
    pkg = os.path.join(repo_path or '', 'package.json')
    if not os.path.isfile(pkg):
        return None
    try:
        with open(pkg) as f:
            data = json.loads(f.read()) or {}
    except Exception:
        return None
    scripts = data.get('scripts', {})
    name = next((n for n in ('dev', 'start') if n in scripts), None)
    if not name:
        return None
    deps = {**data.get('dependencies', {}), **data.get('devDependencies', {})}
    port_str = str(port)
    # --host/-H pin the bind to IPv4 loopback. LIVE-FOUND (2026-07-25): phase 2 runs with
    # --network=none, where the netns has NO IPv6 loopback — vite defaults to ::1 and dies
    # 'EADDRNOTAVAIL ::1:5291' the instant it starts, which looked like a bare boot_timeout.
    if 'vite' in deps:
        return ['npm', 'run', name, '--', '--host', '127.0.0.1', '--port', port_str, '--strictPort']
    if 'next' in deps:
        return ['npm', 'run', name, '--', '-H', '127.0.0.1', '-p', port_str]
    return ['npm', 'run', name]


def install_cmd(repo_path: str) -> list[str] | None:
    """The package-manager install command, keyed on the committed lockfile. None if
    there's no package.json. `--frozen-lockfile` / `npm ci` fail on a repo with no
    committed lockfile — the caller classifies that non-zero exit as install_failed."""
    if not os.path.isfile(os.path.join(repo_path, 'package.json')):
        return None
    if os.path.isfile(os.path.join(repo_path, 'pnpm-lock.yaml')):
        return ['corepack', 'pnpm', 'install', '--frozen-lockfile']
    if os.path.isfile(os.path.join(repo_path, 'yarn.lock')):
        return ['corepack', 'yarn', 'install', '--frozen-lockfile']
    if os.path.isfile(os.path.join(repo_path, 'package-lock.json')):
        return ['npm', 'ci']
    return ['npm', 'install']


class BootServer:
    """Boots a dev server; kills the whole process group on exit. `start_new_session=True`
    + os.killpg guarantees vite/next children die too (preview_boot.py:61)."""

    def __init__(self, repo, cmd, env, port=PORT, startup_s=90):
        self.repo = repo
        self.cmd = cmd
        self.env = env
        self.port = port
        self.startup_s = startup_s
        self.proc = None
        # OUTPUT RING (ported from orchestrator preview_boot.DevServer._output): the dev
        # server's own stdout/stderr used to go to DEVNULL, so a boot that died instantly
        # produced 'didn't come up' with ZERO evidence — the failure was undiagnosable from
        # outside the cage (live 2026-07-25: two canaries boot_timeout'd with no reason).
        # Bounded deque + a drain thread: never blocks the boot, never grows unbounded, and
        # the tail rides into the failure message the worker records.
        self._output = deque(maxlen=_OUTPUT_RING_LINES)
        self._drain = None
        # IPv4 loopback explicitly: the phase-2 netns (--network=none) has no ::1, and
        # 'localhost' can resolve to ::1 first — probe exactly where detect_dev_cmd binds.
        self.url = f'http://127.0.0.1:{port}/'

    def tail(self, lines: int = 12) -> str:
        """The last output lines the dev server produced (newest last), '' when silent."""
        got = list(self._output)[-lines:]
        return '\n'.join(got).strip()

    def best_error_line(self) -> str:
        """The most informative failure line in the ring (ported from orchestrator
        DevServer.best_error_line): a turborepo's LAST line is always the useless
        'ERROR run failed: command exited (1)' while the real error (EADDRNOTAVAIL,
        'Invalid rewrites found', …) sits earlier — scan backwards for the first
        real-error signature, skipping summary boilerplate. '' when nothing matches."""
        for line in reversed(self._output):
            s = line.strip()
            if not s:
                continue
            low = s.lower()
            if (
                any(b in low for b in _ERROR_BOILERPLATE_SUBSTR)
                or low.startswith(_ERROR_BOILERPLATE_PREFIX)
                or low.startswith(_ERROR_WARN_PREFIX)
            ):
                continue
            if any(sig in low for sig in _ERROR_SIGNS_ANYCASE) or any(
                sig in s for sig in _ERROR_SIGNS_CASED
            ):
                return s[:200]
        return ''

    def _evidence(self) -> str:
        # A matched signature line may have scrolled out of the 12-line tail on a
        # chatty boot — prepend it when the tail doesn't already show it.
        tail = self.tail()
        best = self.best_error_line()
        if best and best not in tail:
            return f'{best} | {tail}' if tail else best
        return tail or 'no output'

    def _start_drain(self):
        def pump():
            try:
                for raw in self.proc.stdout:
                    line = (
                        raw.decode('utf-8', 'replace').rstrip()
                        if isinstance(raw, bytes)
                        else raw.rstrip()
                    )
                    if line:
                        self._output.append(line[:400])
            except Exception:  # noqa: BLE001 — a torn pipe must never break the boot
                pass

        self._drain = threading.Thread(target=pump, daemon=True)
        self._drain.start()

    def __enter__(self):
        self.proc = subprocess.Popen(
            self.cmd,
            cwd=self.repo,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            env=self.env,
        )
        self._start_drain()
        for _ in range(self.startup_s * 2):
            try:
                urlopen(self.url, timeout=1)
                return self
            except Exception:
                if self.proc.poll() is not None:
                    # the pipe hit EOF with the exit — a brief join beats racing the
                    # drain thread for the ring's last (often only) lines
                    if self._drain is not None:
                        self._drain.join(timeout=2)
                    raise RuntimeError(
                        f'dev server process exited before it came up '
                        f'(rc={self.proc.returncode}): {self._evidence()}'
                    )
                time.sleep(0.5)
        self._kill()
        if self._drain is not None:
            self._drain.join(timeout=2)
        raise RuntimeError(
            f'dev server did not come up within {self.startup_s}s: {self._evidence()}'
        )

    def __exit__(self, *a):
        self._kill()

    def _kill(self):
        if self.proc is None or self.proc.poll() is not None:
            return
        try:
            pgid = os.getpgid(self.proc.pid)
            os.killpg(pgid, signal.SIGTERM)
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, OSError):
            pass


# GONE: `classify_dump(dump)` — the per-screen login_wall/needs_backend/ok verdict, read off
# the computed-style DOM walk. It claimed "the server is up but rendered nothing ⇒ a live
# backend is missing" and "there is a password field ⇒ login wall". Both verdicts were
# `preview_core.capture_kernel.login_walled` reading a dump only `capture.py` produced, and
# they died with the design twin. `login_wall` / `needs_backend` REMAIN in the §5 taxonomy:
# hard_gate_checks._c7 accepts them from a canary and the basket fixtures are built to
# produce them, so nothing that can still emit one loses its name.


def reason_copy(code: str, detail: str = '') -> str:
    """Honest, user-facing failure copy for a reason_code (§5). Falls back to `detail`."""
    from .types import (
        REASON_BOOT_TIMEOUT,
        REASON_INSTALL_EGRESS_BLOCKED,
        REASON_INSTALL_FAILED,
        REASON_LOGIN_WALL,
        REASON_NEEDS_BACKEND,
        REASON_NO_DEV_SERVER,
    )

    fixed = {
        # Was preview_core.capture_kernel.LOGIN_WALL_MSG; inlined when that package went.
        REASON_LOGIN_WALL: (
            'This screen is behind a sign-in wall, so there was nothing to read '
            'without credentials.'
        ),
        REASON_NEEDS_BACKEND: (
            'This screen needs a running backend — it rendered nothing '
            'on its own. Point it at a screen that renders without '
            'a live server, or connect its backend.'
        ),
        REASON_NO_DEV_SERVER: (
            "No dev/start script found in package.json — there's nothing to boot."
        ),
        REASON_BOOT_TIMEOUT: "The dev server didn't come up in time.",
        REASON_INSTALL_FAILED: (
            'Installing dependencies failed — check the lockfile and that '
            'every dependency is public.'
        ),
        REASON_INSTALL_EGRESS_BLOCKED: (
            'An install step tried to reach a host that is not on the allowlist.'
        ),
    }
    copy = fixed.get(code, detail or 'The boot failed.')
    # boot_timeout/install_failed are the two codes where the app's OWN output is the only
    # actionable thing (2026-07-25: a canary died instantly and the fixed copy said nothing).
    # Append a bounded tail so row.reason names the real cause instead of hiding it.
    if detail and code in (REASON_BOOT_TIMEOUT, REASON_INSTALL_FAILED):
        return f'{copy} — {str(detail).strip()[-600:]}'
    return copy


# Proxy 403 / no-route signatures that mean "egress blocked", not "install broken" (§3.2 tier 3).
# The allowlist proxy stamps BLOCK_SENTINEL in its 403 body; package managers/curl surface a
# "403 from proxy" line. A netns with only the proxy route also yields tunnel-connect failures.
_EGRESS_BLOCK_SIGNS = (
    'VARIC_EGRESS_BLOCKED',
    'not on the cage egress allowlist',
    '403 Forbidden',
    'Received HTTP code 403 from proxy',
    'CONNECT tunnel failed, response 403',
    'tunnel connection failed: 403',
)


def classify_install_failure(stderr: str) -> str:
    """A non-zero install → install_egress_blocked (a §8 honest outcome naming the host) if the
    stderr shows a proxy block, else install_failed. Best-effort string match; the definitive
    egress enforcement is the netns, proven live at the hard gate."""
    from .types import REASON_INSTALL_EGRESS_BLOCKED, REASON_INSTALL_FAILED

    s = stderr or ''
    if any(sign in s for sign in _EGRESS_BLOCK_SIGNS):
        return REASON_INSTALL_EGRESS_BLOCKED
    return REASON_INSTALL_FAILED


def run_install_phase(work_path, dev_cmd, env, limits) -> dict:
    """PHASE 1 (§2.3): detect the dev cmd + `npm|yarn|pnpm install` into the work volume, then
    stop. Runs in the proxy-only netns (egress to the allowlist proxy). Returns a dict the host
    reads to decide whether phase 2 runs: {ok, reason_code, reason, detected_cmd, install_ms}.
    A repo-attributable miss (no_dev_server / install_failed / install_egress_blocked) is an
    honest §5 outcome, NOT a raised error."""
    from .types import REASON_INSTALL_FAILED, REASON_NO_DEV_SERVER, REASON_OK

    t0 = time.monotonic()
    cmd = list(dev_cmd) if dev_cmd else detect_dev_cmd(work_path, None, PORT)
    if not cmd:
        return {
            'ok': False,
            'reason_code': REASON_NO_DEV_SERVER,
            'reason': reason_copy(REASON_NO_DEV_SERVER),
            'detected_cmd': None,
            'install_ms': 0,
        }

    icmd = install_cmd(work_path)
    if icmd:
        try:
            proc = subprocess.run(
                icmd,
                cwd=work_path,
                env=env,
                capture_output=True,
                text=True,
                timeout=limits.install_wall_s,
            )
        except subprocess.TimeoutExpired:
            return {
                'ok': False,
                'reason_code': REASON_INSTALL_FAILED,
                'reason': reason_copy(REASON_INSTALL_FAILED, 'install timed out'),
                'detected_cmd': cmd,
                'install_ms': int((time.monotonic() - t0) * 1000),
            }
        if proc.returncode != 0:
            code = classify_install_failure(proc.stderr or '')
            return {
                'ok': False,
                'reason_code': code,
                'reason': reason_copy(code, (proc.stderr or '')[-400:]),
                'detected_cmd': cmd,
                'install_ms': int((time.monotonic() - t0) * 1000),
            }
    return {
        'ok': True,
        'reason_code': REASON_OK,
        'reason': '',
        'detected_cmd': cmd,
        'install_ms': int((time.monotonic() - t0) * 1000),
    }


def run_capture_phase(work_path, dev_cmd, screens, env, limits, install_ms=0):
    """PHASE 2 (§2.3): boot the dev server on localhost with NO egress (loopback only) and
    prove it answers. `dev_cmd` is the cmd resolved in phase 1; deps already live in the work
    volume. Returns the BootResult. Only genuine infra faults propagate as CageError.

    `screens` is the HOST's artifact request and is carried, not rendered: the renderer was
    `capture.py` (design twin) and it is gone, so this phase returns no ScreenCaptures. The
    host-side copy-out still iterates the requested screens (podman._read_result) and still
    guards every read, because /out is attacker-controlled whether or not OUR entrypoint
    writes into it."""
    from .types import (
        REASON_BOOT_TIMEOUT,
        REASON_NO_DEV_SERVER,
        REASON_OK,
        BootResult,
    )

    cmd = list(dev_cmd) if dev_cmd else detect_dev_cmd(work_path, None, PORT)
    if not cmd:
        return BootResult(
            ok=False,
            reason=reason_copy(REASON_NO_DEV_SERVER),
            reason_code=REASON_NO_DEV_SERVER,
            install_ms=install_ms,
        )

    t1 = time.monotonic()
    try:
        with BootServer(work_path, cmd, env, port=PORT, startup_s=limits.boot_wall_s):
            boot_ms = int((time.monotonic() - t1) * 1000)
    except RuntimeError as exc:  # BootServer: didn't bind / exited early
        # real boot_ms, not the dataclass-default 0 — an instant death used to report
        # boot_ms 0, indistinguishable from "boot never attempted" (live 2026-07-25)
        return BootResult(
            ok=False,
            detected_cmd=cmd,
            reason=reason_copy(REASON_BOOT_TIMEOUT, str(exc)),
            reason_code=REASON_BOOT_TIMEOUT,
            install_ms=install_ms,
            boot_ms=int((time.monotonic() - t1) * 1000),
        )

    # L1: reaching here means the server bound and answered its first probe. That IS the
    # outcome now — there is no page read to downgrade it to login_wall/needs_backend.
    return BootResult(
        ok=True,
        reason_code=REASON_OK,
        detected_cmd=cmd,
        install_ms=install_ms,
        boot_ms=boot_ms,
    )


def run_boot_and_capture(work_path, dev_cmd, screens, env, limits):
    """Single-process install→boot, used by InlineExecutor (host, no isolation) and as the
    back-compat wrapper. The real cage runs the two phases in SEPARATE containers
    (cage_entrypoint), but inline has no network split so it just chains them. Returns a
    BootResult with the §5 reason_code; only genuine infra faults propagate as CageError."""
    from .types import BootResult

    inst = run_install_phase(work_path, dev_cmd, env, limits)
    if not inst['ok']:
        return BootResult(
            ok=False,
            reason=inst['reason'],
            reason_code=inst['reason_code'],
            detected_cmd=inst['detected_cmd'],
            install_ms=inst['install_ms'],
        )
    return run_capture_phase(
        work_path, inst['detected_cmd'], screens, env, limits, inst['install_ms']
    )
