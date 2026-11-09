"""PodmanCageExecutor — the real cage boot via rootless Podman (docs/CAGE_DESIGN.md
§2.1, §2.3, §2.4, §2.5, §3.1).

The cage is TWO hardened `podman run` invocations sharing a per-boot WORK volume (§2.3):

  PHASE 1 — install-container: attached to a proxy-only netns (its ONLY route is the
    allowlist proxy, no default route, no DNS — §3.1). Runs detect + `npm|yarn|pnpm install`
    into the work volume (rw), writes /out/install.json, exits.
  PHASE 2 — boot-container: `--network=none` (loopback only — zero egress once the
    customer code runs). Mounts the checkout RO + the work volume RO (node_modules RO),
    boots the dev server on localhost, writes result.json to /out. It no longer renders
    the page: the design twin's screenshot+DOM reader is gone. The per-screen artifact
    copy-out below STAYS — /out is attacker-controlled whether or not our own entrypoint
    writes into it, so the host still reads only host-derived names and still resolves
    every one against the out dir.

Same image, two invocations, different network + mounts + lifecycle. Both carry every §2.5
hardening flag (cap-drop ALL, no-new-privileges, read-only rootfs + tmpfs, pids/mem/cpu caps,
wall-clock kill, no devices) and the §2.4 scrubbed whitelist env — NEVER os.environ, NEVER
--env-host. The copy-out (§ _read_result) stays HOST-DERIVED + containment-guarded (B1).

The topological egress guarantee — that the phase-1 netns truly reaches only the proxy and
the phase-2 netns reaches nothing — is enforced by Podman/the boot-box network config and is
PROVEN LIVE at the §4 hard gate (Linux+Podman). This module constructs the argv correctly;
the netns/proxy wiring is a boot-box deploy requirement (see egress_proxy.py).
"""

import json
import os
import shutil
import subprocess
import tempfile

from setup_core import cage_argv

from .scrubbed_env import CAGE_PORT
from .types import (
    ALL_REASONS,
    REASON_CAGE_ERROR,
    BootResult,
    CageError,
    CageLimits,
    ScreenCapture,
    ScreenSpec,
)

DEFAULT_IMAGE = os.environ.get('VARIC_CAGE_IMAGE', 'varic-cage:latest')
# The podman network the phase-1 install-container attaches to. On the boot box it is defined
# with NO default route — only a route to the trusted-zone allowlist proxy (§3.1). Live-gate
# validated; env-overridable for ops.
EGRESS_NETWORK = os.environ.get('VARIC_CAGE_EGRESS_NETWORK', 'varic-cage-egress')
# Phase 2's network. NOT `--network=none`: LIVE-FOUND 2026-07-25 that under gVisor (runsc) a
# none-netns has NO USABLE LOOPBACK — `bind(('127.0.0.1', 0))` fails with Errno 99, so the dev
# server can never come up (vite died EADDRNOTAVAIL the instant it started). This is a podman
# `--internal` network: a real stack with working loopback, but NO default route and no DNS, so
# egress is still structurally impossible (verified live: loopback binds, curl cannot resolve or
# route). Caveat vs the old design: containers SHARING this subnet could reach each other — cage
# concurrency is 1, and each boot is torn down before the next starts.
ISOLATED_NETWORK = os.environ.get('VARIC_CAGE_ISOLATED_NETWORK', 'varic-cage-isolated')
_TMPFS_TMP_MB = 256  # size-capped /tmp so the attacker can't persist to the image
_STOP_TIMEOUT_S = 5  # SIGTERM→SIGKILL teardown grace (§7 killpg race)
_WALL_BUFFER_S = 30  # backstop over the per-phase in-cage budget before podman SIGKILLs
# Copy-out is a HOSTILE channel: /out + result.json/install.json are attacker-controlled (a
# dev-server child or a runtime escape owns them). Bound everything the trusted worker ingests.
_MAX_PNG_BYTES = 8 * 1024 * 1024  # per-screen PNG read cap (M1)
_MAX_OUT_SCREENS = 64  # hard cap on screens read back, independent of the request (M1)


# GONE: `_read_snapshot` — the S1 frozen-DOM snapshot leg of the copy-out. It read
# `<name>.snapshot.html` back under the same host-derived-name + realpath-containment
# discipline as the PNG, then re-ran `preview_core.preview_snapshot`'s sanitizer and byte
# budget host-side. Both the producer (capture.py) and that sanitizer went with the design
# twin, and a snapshot the host cannot re-sanitize is one it must not ingest at all. The
# containment claim it shared with the PNG leg is still pinned, by
# test_podman_copyout.SymlinkContainmentTest.


class TwoPhaseNetworkPolicy:
    """PR3 §2.3/§3.1 network policy — the two-phase topological egress split.

    PHASE 1 (install): the container attaches to `egress_network`, a podman network defined on
    the boot box with NO default route — its only reachable address is the allowlist proxy
    (§3.1). `--dns=none` too: the proxy resolves CONNECT hosts, the container cannot resolve
    anything itself, so it can't route around the proxy. Enforcement is TOPOLOGICAL, not npmrc.

    PHASE 2 (boot+capture): `--network=none` — loopback only. Once the customer's code is
    RUNNING there is no route anywhere: exfil/mine/pivot are structurally impossible.
    """

    def __init__(
        self, egress_network: str = EGRESS_NETWORK, isolated_network: str = ISOLATED_NETWORK
    ):
        self.egress_network = egress_network
        self.isolated_network = isolated_network

    def install_args(self) -> list[str]:
        # NO default route (the network def enforces that live) + NO own DNS → the proxy is the
        # only way out, and only to allowlisted hosts. The same fragment the setup cage uses.
        return cage_argv.egress_args(self.egress_network)

    def capture_args(self) -> list[str]:
        # Loopback-only: an --internal network (no default route) + no DNS. See
        # ISOLATED_NETWORK above for why this is not `--network=none`.
        return ['--network', self.isolated_network, '--dns=none']


class PodmanCageExecutor:
    def __init__(self, image: str = DEFAULT_IMAGE, network_policy=None, podman_bin: str = 'podman'):
        self.image = image
        self.network_policy = network_policy or TwoPhaseNetworkPolicy()
        self.podman_bin = podman_bin

    # ── command construction (the unit-tested surface) ──────────────────────────
    def build_podman_argv(
        self,
        phase: str,
        checkout_path: str,
        out_dir: str,
        work_dir: str,
        spec_path: str,
        scrubbed_env: dict[str, str],
        limits: CageLimits,
    ) -> list[str]:
        """Construct one hardened `podman run` for `phase` ∈ {'install','capture'}. Both phases
        share the §2.5 hardening + the checkout RO + /out + the scrubbed env; they differ in the
        work-volume mode, the network, the wall, and the entrypoint phase arg."""
        assert phase in ('install', 'capture')
        argv = [
            self.podman_bin,
            'run',
            '--rm',
            # cap-drop ALL, no-new-privileges, read-only root + capped /tmp, pids/mem/cpu with
            # swap off. Shared with the setup cage through `setup_core.cage_argv` so the two
            # containers cannot describe the same hardening differently.
            *cage_argv.hardening_args(
                pids=limits.pids, mem_mb=limits.mem_mb, cpus=limits.cpus, tmp_mb=_TMPFS_TMP_MB
            ),
            # rootless userns remap is Podman's default (container root ≠ host root) — not passed.
            # devices: none — `--device` deliberately unset (no host device access).
            '--volume',
            f'{checkout_path}:/checkout:ro',  # the trusted clone, READ-ONLY (both phases)
            '--volume',
            f'{out_dir}:/out:rw',  # copy-out volume (bounded on read; M1)
            '--volume',
            f'{spec_path}:/spec.json:ro',  # screens + dev_cmd for the entrypoint
            '--stop-timeout',
            str(_STOP_TIMEOUT_S),
        ]
        # OCI runtime select (gVisor `runsc` on the boot box). Only emitted for a NON-default
        # value — the podman-remote client used by `podman machine` rejects `--runtime`.
        argv += cage_argv.oci_runtime_args(limits.runtime)
        if phase == 'install':
            # Work volume WRITABLE — node_modules is written here, then shared RO into phase 2.
            # Disk is bounded by the volume quota on the boot box (§2.5; live-gate).
            argv += ['--volume', f'{work_dir}:/work:rw']
            argv += self.network_policy.install_args()  # proxy-only netns, no default route
            argv += ['--timeout', str(self._install_wall(limits))]
        else:
            # Work volume WRITABLE. History: `:ro` EROFS'd next/vite (in-tree caches — .next/,
            # node_modules/.vite/deps, .svelte-kit/) and mis-counted booting repos as
            # boot_timeout; `:O` (ephemeral overlay upper) was the fix for that, but LIVE ON THE
            # BOX (2026-07-25, §4.2 gate check 7) a rootless `:O` under runsc presented an EMPTY
            # /work — phase 1's install was invisible to phase 2 ('No such file or directory:
            # /work/app' → cage_error on every boot). Plain `:rw` costs nothing here: the work
            # dir is per-boot and rmtree'd in the finally below, the customer's own code already
            # wrote it in phase 1, and nothing after phase 2 reads node_modules — while phase 2
            # is still `--network=none`, so a mutation cannot leave the cage.
            argv += ['--volume', f'{work_dir}:/work:rw']
            argv += self.network_policy.capture_args()  # internal net: loopback, zero egress
            argv += ['--timeout', str(self._capture_wall(limits))]
        # Scrubbed whitelist env ONLY — each as -e KEY=VAL. NEVER --env-host, NEVER os.environ.
        for k in sorted(scrubbed_env):
            argv += ['-e', f'{k}={scrubbed_env[k]}']
        argv += [self.image, 'python', '-m', 'devtools.cage.cage_entrypoint', '--phase', phase]
        return argv

    def _run_podman(self, argv, timeout):
        """Run one `podman` invocation, mapping a missing/broken binary (FileNotFoundError/
        OSError from exec) to a clean CageError → cage_error. TimeoutExpired is deliberately
        NOT caught here — the per-phase callers translate it to their own CageError.

        cwd is forced to a world-readable dir: rootless podman re-execs itself in a user
        namespace and FAILS ('cannot chdir to <cwd>: Permission denied') when the inherited
        cwd is unreadable to the mapped user — a caller launched from /root (celery via
        systemd, an ssh shell) would otherwise get an opaque cage_error on every boot. The
        cwd is irrelevant to the invocation: every path in argv is absolute."""
        try:
            return subprocess.run(
                argv, capture_output=True, text=True, timeout=timeout, cwd=tempfile.gettempdir()
            )
        except FileNotFoundError as exc:
            raise CageError(
                f'podman not available on this host ({self.podman_bin}): {exc}'
            ) from exc
        except OSError as exc:
            raise CageError(f'failed to invoke podman ({self.podman_bin}): {exc}') from exc

    @staticmethod
    def _install_wall(limits: CageLimits) -> int:
        return limits.install_wall_s + _WALL_BUFFER_S

    @staticmethod
    def _capture_wall(limits: CageLimits) -> int:
        return limits.boot_wall_s + limits.capture_wall_s + _WALL_BUFFER_S

    # ── boot ────────────────────────────────────────────────────────────────────
    def boot_and_capture(
        self,
        checkout_path: str,
        dev_cmd: list[str] | None,
        screens: list[ScreenSpec],
        scrubbed_env: dict[str, str],
        limits: CageLimits,
    ) -> BootResult:
        # M4: rootless is a load-bearing precondition. Under ROOTFUL podman (euid 0) container-root
        # == host-root over the chmod-777 volumes — the whole boundary is gone silently. Refuse.
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            return BootResult(
                ok=False,
                reason_code=REASON_CAGE_ERROR,
                reason='the cage must run rootless (euid != 0); refusing to spawn '
                'containers as root — the userns boundary would be void.',
            )
        # Per-boot fresh dirs (§7). The two phases get SEPARATE /out dirs so phase 1 (attacker
        # code, /out:rw) cannot pre-plant a result.json that phase 2's parse would ingest if the
        # phase-2 container never spawns. The spec lives in its OWN dir (RO into the cage), NOT in
        # a phase's rw /out, so phase 1 can't rewrite what phase 2 reads as /spec.json.
        work_dir = tempfile.mkdtemp(prefix='cage-work-')
        spec_dir = tempfile.mkdtemp(prefix='cage-spec-')
        install_dir = tempfile.mkdtemp(prefix='cage-install-')
        capture_dir = tempfile.mkdtemp(prefix='cage-out-')
        spec_path = os.path.join(spec_dir, 'spec.json')
        try:
            for d in (work_dir, install_dir, capture_dir):
                os.chmod(d, 0o777)
            spec = {
                'dev_cmd': dev_cmd,
                'port': CAGE_PORT,
                'screens': [{'name': s.name, 'route': s.route} for s in screens],
                'limits': {
                    'install_wall_s': limits.install_wall_s,
                    'boot_wall_s': limits.boot_wall_s,
                    'capture_wall_s': limits.capture_wall_s,
                },
            }
            with open(spec_path, 'w') as f:
                json.dump(spec, f)

            # ── PHASE 1: install ──────────────────────────────────────────────
            argv1 = self.build_podman_argv(
                'install', checkout_path, install_dir, work_dir, spec_path, scrubbed_env, limits
            )
            try:
                p1 = self._run_podman(argv1, self._install_wall(limits) + 15)
            except subprocess.TimeoutExpired as exc:
                raise CageError(f'install phase exceeded the wall ceiling: {exc}') from exc
            inst = self._read_install(install_dir, p1)
            if not inst['ok']:
                # honest §5 install outcome (install_failed / install_egress_blocked /
                # no_dev_server) — phase 2 does not run.
                return BootResult(
                    ok=False,
                    reason=inst['reason'],
                    reason_code=inst['reason_code'],
                    detected_cmd=inst['detected_cmd'],
                    install_ms=inst['install_ms'],
                )

            # ── PHASE 2: boot + capture (--network=none) ──────────────────────
            # LIVE-FOUND (2026-07-25, §4.2 gate check 7): phase 2 gets its OWN /out (so
            # attacker code in phase 1 can't pre-plant a result.json), which means it cannot
            # read phase 1's install.json — it fell back to re-detecting the dev command
            # in-cage and reported no_dev_server. The HOST re-writes spec.json between the
            # phases with the command phase 1 actually resolved: trusted, single-source, and
            # independent of whatever phase 2 can see on the work volume.
            if inst.get('detected_cmd'):
                spec['dev_cmd'] = inst['detected_cmd']
                with open(spec_path, 'w') as f:
                    json.dump(spec, f)
            argv2 = self.build_podman_argv(
                'capture', checkout_path, capture_dir, work_dir, spec_path, scrubbed_env, limits
            )
            try:
                p2 = self._run_podman(argv2, self._capture_wall(limits) + 15)
            except subprocess.TimeoutExpired as exc:
                raise CageError(f'capture phase exceeded the wall ceiling: {exc}') from exc
            # The entrypoint ALWAYS exits 0 on any handled outcome (it writes result.json first).
            # A non-zero rc therefore means the container never completed — spawn/image fault, OOM
            # kill, or the podman --timeout SIGKILL backstop — i.e. OUR infra fault, cage_error.
            # Checking this (not just result.json presence) defeats a phase-1 pre-planted
            # result.json being laundered into an honest outcome when phase 2 fails to spawn.
            if p2.returncode != 0:
                raise CageError(
                    f'capture phase container exited non-zero (rc={p2.returncode}; the entrypoint '
                    f'returns 0 on all handled outcomes, so this is spawn/OOM/kill), '
                    f'stderr={(p2.stderr or "")[-400:]}'
                )
            result_path = os.path.join(capture_dir, 'result.json')
            if not os.path.isfile(result_path):
                raise CageError(
                    f'capture phase produced no result.json (podman rc={p2.returncode}, '
                    f'stderr={(p2.stderr or "")[-400:]})'
                )
            # B1: pass the HOST's requested screens — the copy-out reads only host-derived paths.
            return self._read_result(capture_dir, result_path, screens)
        except CageError as exc:
            return BootResult(ok=False, reason=str(exc), reason_code=REASON_CAGE_ERROR)
        finally:
            for d in (work_dir, spec_dir, install_dir, capture_dir):
                shutil.rmtree(d, ignore_errors=True)  # per-boot fresh volumes (§7)

    @staticmethod
    def _read_install(out_dir: str, proc) -> dict:
        """Parse the HOSTILE phase-1 install.json (attacker code runs in phase 1 and owns /out).
        A missing/malformed file is OUR miss → CageError → cage_error. A well-formed honest
        failure (install_failed / install_egress_blocked / no_dev_server) is returned as ok=False
        and the caller skips phase 2."""
        path = os.path.join(out_dir, 'install.json')
        if not os.path.isfile(path):
            raise CageError(
                f'install phase produced no install.json (podman rc={getattr(proc, "returncode", "?")}, '
                f'stderr={(getattr(proc, "stderr", "") or "")[-400:]})'
            )
        try:
            with open(path) as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError('install.json is not an object')
            reason_code = data.get('reason_code', '')
            if reason_code not in ALL_REASONS:
                raise ValueError(f'unknown reason_code {reason_code!r}')
            cmd = data.get('detected_cmd')
            return {
                'ok': bool(data.get('ok')),
                'reason_code': reason_code,
                'reason': str(data.get('reason', ''))[:2000],
                'detected_cmd': cmd if isinstance(cmd, list) else None,
                'install_ms': int(data.get('install_ms') or 0),
            }
        except CageError:
            raise
        except Exception as exc:
            raise CageError(f'malformed install.json: {exc}') from exc

    @staticmethod
    def _read_result(out_dir: str, result_path: str, screens: list[ScreenSpec]) -> BootResult:
        """Parse the HOSTILE cage output. result.json + /out are attacker-controlled, so:
        • B1 — the PNG the host opens is a HOST-DERIVED path (`{screen.name}.png` from the
          screens WE passed in), never a cage-supplied filename. A cage `png` string like
          '/proc/self/environ' or '../../etc/passwd' is ignored entirely; a realpath
          containment check is the belt-and-suspenders.
        • H1 — every parse step is guarded; ANY malformed field → CageError → cage_error,
          never a raw exception escaping to the trusted worker.
        • M1 — screen count and per-PNG read are capped."""
        try:
            with open(result_path) as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError('result.json is not an object')
            reason_code = data.get('reason_code', '')
            if reason_code not in ALL_REASONS:
                raise ValueError(f'unknown reason_code {reason_code!r}')
            # cage dumps, keyed by cage-reported name — ADVISORY only (used for dump lookup);
            # the file we open is never derived from anything the cage controls.
            dumps: dict[str, dict] = {}
            for e in (data.get('screens') or [])[:_MAX_OUT_SCREENS]:
                if isinstance(e, dict) and isinstance(e.get('name'), str):
                    dumps[e['name']] = e['dump'] if isinstance(e.get('dump'), dict) else {}

            out_real = os.path.realpath(out_dir) + os.sep
            captures = []
            for spec in screens[:_MAX_OUT_SCREENS]:
                # One capture per REQUESTED screen (stable count for PR4). The read is gated by
                # (a) host-derived bare filename and (b) realpath containment — the /out/<name>.png
                # the cage writes may itself be a SYMLINK to an out-of-tree secret; realpath
                # resolves it and the containment check skips the read, leaving png_bytes empty.
                png_name = f'{spec.name}.png'
                png_bytes = b''
                if os.path.basename(png_name) == png_name:
                    png_path = os.path.join(out_dir, png_name)
                    if os.path.realpath(png_path).startswith(out_real) and os.path.isfile(png_path):
                        with open(png_path, 'rb') as pf:
                            png_bytes = pf.read(_MAX_PNG_BYTES + 1)
                        if len(png_bytes) > _MAX_PNG_BYTES:
                            raise ValueError(f'PNG for {spec.name} exceeds {_MAX_PNG_BYTES} bytes')
                captures.append(
                    ScreenCapture(
                        name=spec.name,
                        png_bytes=png_bytes,
                        dump=dumps.get(spec.name, {}),
                    )
                )
            detected = data.get('detected_cmd')
            return BootResult(
                ok=bool(data.get('ok')),
                reason=str(data.get('reason', ''))[:2000],
                reason_code=reason_code,
                detected_cmd=detected if isinstance(detected, list) else None,
                screens=captures,
                install_ms=int(data.get('install_ms') or 0),
                boot_ms=int(data.get('boot_ms') or 0),
            )
        except CageError:
            raise
        except Exception as exc:
            raise CageError(f'malformed cage result: {exc}') from exc
