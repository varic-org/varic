"""Cage Stage-2 security HARD GATE — executable §4.2 checklist (docs/CAGE_DESIGN.md §4.1, §4.2).

    python -m devtools.cage.hard_gate [--json]

§4.2 is prose in the design doc. This encodes its 7 live-enforcement checks as executable
asserts with PASS / FAIL / STOP / SKIP output, so the boot-box session is "run the script,
read the verdict" instead of hand-executing prose.

WHAT THIS IS AND IS NOT
-----------------------
The 7 checks are LIVE, TOPOLOGICAL asserts that only mean something on the gVisor boot box
(Linux + rootless Podman + the `varic-cage-egress` internal network + the running allowlist
proxy, per §4.1). Each is FAIL-OPEN if skipped — the danger is spelled out per check.

On a machine that is NOT the boot box (e.g. a dev Mac), the box topology is absent. This
runner DETECTS that and SKIPs every live check with an explanation — it NEVER reports PASS for
a check it could not actually execute. A Mac run is therefore "not a gate pass" (exit 2), not a
green light.

A separate PREFLIGHT section runs the PURE proxy-filter logic the gate depends on (CONNECT
parsing, exact-match allowlist, non-443 refusal, the DNS-rebind guard). That logic is
Mac-runnable and hermetic, so it gives real PASS/FAIL everywhere and catches a broken filter
BEFORE anyone provisions the box. It is explicitly NOT the live gate.

EXIT CODES
----------
    0  box-ready AND all 7 live checks PASS               → the gate passed; Slice D may flip.
    1  a preflight assert FAILED, or a live check FAILED/STOPPED (a real finding).
    2  live checks were SKIPPED (not the boot box) and nothing failed → gate NOT executed here.

WHERE THE CODE IS
-----------------
This module keeps the CLI (`main`), the host probe, the shared subprocess/proxy/harness
helpers, and the runner that turns CHECKS into results; it re-exports every name it used
to bind, so `python -m devtools.cage.hard_gate` and every importer are untouched.

  - `hard_gate_checks`    — the 7 live §4.2 checks and the CHECKS table
  - `hard_gate_preflight` — the hermetic, Mac-runnable proxy-filter asserts

Nothing about WHAT THE GATE PERMITS moved, or could: the allowlist and the CONNECT
filter live in `egress_proxy`, which this file only ever calls.

The siblings reach back through `hard_gate_ns.hg`, never by value — see that module's
docstring for the patch seams that depend on it.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import socket
import subprocess
from dataclasses import dataclass, field
from urllib.parse import urlparse

from .hard_gate_checks import (
    CHECKS,  # noqa: F401  (re-exported: patched by test_hard_gate, read by run_gate)
    Check,  # noqa: F401  (re-exported: imported from hard_gate by test_hard_gate)
    _c1,  # noqa: F401  (re-exported: reached as hg._c1)
    _c2,  # noqa: F401  (re-exported: reached as hg._c2)
    _c3,  # noqa: F401  (re-exported: reached as hg._c3)
    _c4,  # noqa: F401  (re-exported: called directly by test_hard_gate)
    _c5,  # noqa: F401  (re-exported: reached as hg._c5)
    _c6,  # noqa: F401  (re-exported: reached as hg._c6)
    _c7,  # noqa: F401  (re-exported: called directly by test_hard_gate)
)
from .hard_gate_preflight import (
    preflight,  # noqa: F401  (re-exported: patched by test_hard_gate, called by main)
)

PASS, FAIL, STOP, SKIP, INFO = 'PASS', 'FAIL', 'STOP', 'SKIP', 'INFO'

_FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures')
# Where the gate script (trusted zone) reaches the running allowlist proxy. On the boot box set
# VARIC_GATE_PROXY_URL to the cage-bridge gateway (e.g. http://10.89.0.1:8118). Default loopback.
_PROXY_URL = os.environ.get('VARIC_GATE_PROXY_URL', 'http://127.0.0.1:8118')


@dataclass
class Result:
    n: int
    title: str
    status: str
    detail: str = ''


@dataclass
class HostFacts:
    os_name: str
    podman: str | None
    runsc: bool
    egress_net: str
    reasons: list[str] = field(default_factory=list)

    @property
    def box_ready(self) -> bool:
        return self.os_name == 'Linux' and bool(self.podman) and self.runsc


# ── environment probing ─────────────────────────────────────────────────────────
def _run(cmd: list[str], timeout: int = 30, env: dict | None = None):
    """(rc, stdout, stderr). rc=127 if the binary is missing, 124 on timeout — never raises."""
    try:
        p = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, **(env or {})}
        )
        return p.returncode, p.stdout or '', p.stderr or ''
    except FileNotFoundError:
        return 127, '', f'{cmd[0]}: not found'
    except subprocess.TimeoutExpired:
        return 124, '', f'{cmd[0]}: timed out after {timeout}s'


def _egress_network_name() -> str:
    try:
        from .podman import EGRESS_NETWORK

        return EGRESS_NETWORK
    except Exception:
        return os.environ.get('VARIC_CAGE_EGRESS_NETWORK', 'varic-cage-egress')


def host_facts() -> HostFacts:
    os_name = platform.system()
    podman = shutil.which('podman')
    runsc = False
    reasons: list[str] = []
    if os_name != 'Linux':
        reasons.append(f'host OS is {os_name}, not Linux — the boot box is Linux+Podman+gVisor')
    if not podman:
        reasons.append('podman not on PATH')
    else:
        # gVisor present? runsc on PATH, or podman lists it as an OCI runtime.
        if shutil.which('runsc'):
            runsc = True
        else:
            rc, out, _ = _run([podman, 'info', '--format', '{{json .Host.OCIRuntime}}'], timeout=20)
            runsc = rc == 0 and 'runsc' in (out or '')
        if not runsc:
            reasons.append('gVisor `runsc` runtime not detected (not the hardened boot box)')
    return HostFacts(
        os_name=os_name,
        podman=podman,
        runsc=runsc,
        egress_net=_egress_network_name(),
        reasons=reasons,
    )


# ── proxy helpers (used by the box paths of checks 5 & 6) ────────────────────────
def _connect_through_proxy(proxy_url: str, host: str, port: int, timeout: int = 8):
    """Send one CONNECT through the running proxy. Returns (status_int|None, raw_response).
    Raises OSError if the proxy itself is unreachable (caller turns that into STOP/SKIP)."""
    u = urlparse(proxy_url)
    with socket.create_connection((u.hostname, u.port or 8118), timeout=timeout) as s:
        s.sendall((f'CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n').encode())
        data = s.recv(4096).decode('latin-1', 'ignore')
    m = re.match(r'HTTP/\d\.\d\s+(\d+)', data.split('\r\n', 1)[0])
    return (int(m.group(1)) if m else None), data


def _cage_image() -> str:
    try:
        from .podman import DEFAULT_IMAGE

        return DEFAULT_IMAGE
    except Exception:
        return os.environ.get('VARIC_CAGE_IMAGE', 'varic-cage:latest')


def _podman_egress(facts: HostFacts, sh: str, extra: list[str] | None = None, timeout: int = 40):
    """`podman run --rm --network <egress-net> --dns=none [--runtime runsc] [extra] <img> sh -c`."""
    argv = [facts.podman, 'run', '--rm', '--network', facts.egress_net, '--dns=none']
    if facts.runsc:
        argv += ['--runtime', 'runsc']
    argv += (extra or []) + [_cage_image(), 'sh', '-c', sh]
    return _run(argv, timeout=timeout)


def _harness_json(target: str, timeout: int = 900):
    """Run the basket harness (real cage executor, runsc) and return its parsed --json dict."""
    rc, out, err = _run(
        [
            'python',
            '-m',
            'devtools.cage.harness',
            target,
            '--executor',
            'cage',
            '--runtime',
            'runsc',
            '--json',
        ],
        timeout=timeout,
    )
    try:
        return rc, json.loads(out), err
    except Exception:
        return rc, None, (err or out)


def _entry_reason(data, name: str) -> str:
    """Per-entry failure reason from the harness --json 'details' key (additive, 2026-07-27).
    An OLD harness on the box PATH has no 'details' — return '' rather than crash the gate.
    The text is attacker-influenced (BootServer ring tail from hostile /out): bound it and
    only ever embed it in printed detail, never in a command."""
    details = (data or {}).get('details')
    entry = details.get(name) if isinstance(details, dict) else None
    reason = entry.get('reason') if isinstance(entry, dict) else None
    return str(reason)[-600:] if reason else ''


# ── rendering + main ─────────────────────────────────────────────────────────────
def _skip_detail(c: Check, facts: HostFacts) -> str:
    why = '; '.join(facts.reasons) or 'not the boot box'
    return (
        f'asserts: {c.asserts}\n'
        f'        command: {c.command}\n'
        f'        fail-open if skipped: {c.fail_open}\n'
        f'        skipped because: {why}'
    )


def run_gate(facts: HostFacts) -> list[Result]:
    results: list[Result] = []
    for c in CHECKS:
        if not facts.box_ready:
            results.append(Result(c.n, c.title, SKIP, _skip_detail(c, facts)))
            continue
        try:
            status, detail = c.runner(facts)
        except Exception as exc:  # a runner fault is not a PASS
            status, detail = FAIL, f'check runner raised {type(exc).__name__}: {exc}'
        results.append(Result(c.n, c.title, status, detail))
    return results


def main() -> int:
    ap = argparse.ArgumentParser(prog='python -m devtools.cage.hard_gate')
    ap.add_argument('--json', action='store_true', help='machine-readable summary')
    args = ap.parse_args()

    facts = host_facts()
    pre = preflight()
    gate = run_gate(facts)

    pre_failed = any(r.status == FAIL for r in pre)
    gate_bad = any(r.status in (FAIL, STOP) for r in gate)
    gate_passed = facts.box_ready and all(r.status == PASS for r in gate)
    exit_code = 1 if (pre_failed or gate_bad) else (0 if gate_passed else 2)

    if args.json:
        print(
            json.dumps(
                {
                    'host': {
                        'os': facts.os_name,
                        'podman': bool(facts.podman),
                        'runsc': facts.runsc,
                        'box_ready': facts.box_ready,
                        'reasons': facts.reasons,
                    },
                    'preflight': [
                        {'title': r.title, 'status': r.status, 'detail': r.detail} for r in pre
                    ],
                    'gate': [
                        {'n': r.n, 'title': r.title, 'status': r.status, 'detail': r.detail}
                        for r in gate
                    ],
                    'exit_code': exit_code,
                },
                indent=2,
            )
        )
        return exit_code

    print('\nCAGE STAGE-2 SECURITY HARD GATE — docs/CAGE_DESIGN.md §4.2')
    print(
        f'host: {facts.os_name} | podman: {"yes" if facts.podman else "no"} | '
        f'gVisor runsc: {"yes" if facts.runsc else "no"} | box-ready: {facts.box_ready}'
    )
    if not facts.box_ready:
        print(
            'NOT the boot box — the 7 live checks below SKIP (never false-PASS). '
            'Reasons: ' + ('; '.join(facts.reasons) or 'n/a')
        )

    print(
        '\n── preflight: pure proxy-filter logic (Mac-runnable; proves the code, NOT the live gate) ──'
    )
    for r in pre:
        print(f'  [{r.status:<4}] {r.title}')
        if r.detail and r.status != PASS:
            print(f'         {r.detail}')

    print(
        '\n── §4.2 live hard-gate checks (BOX-ONLY; must PASS under runsc before Slice D flips) ──'
    )
    for r in gate:
        print(f'  [{r.status:<4}] {r.n}. {r.title}')
        if r.detail:
            for ln in r.detail.splitlines():
                print(f'         {ln}')

    n_skip = sum(1 for r in gate if r.status == SKIP)
    n_pass = sum(1 for r in gate if r.status == PASS)
    print('\nVERDICT:')
    if gate_passed:
        print(
            f'  GATE PASS — {n_pass}/7 live checks PASS on the gVisor boot box. Slice D may flip the default.'
        )
    elif gate_bad:
        print('  GATE FAIL — a live check FAILED or STOPPED (see above). Do NOT flip the default.')
    else:
        print(
            f'  NOT EXECUTED HERE — {n_skip}/7 live checks SKIPPED (not the boot box). '
            'This is NOT a gate pass. Run on the gVisor boot box.'
        )
    print(
        f'  preflight: {sum(1 for r in pre if r.status == PASS)}/{len(pre)} proxy-logic asserts PASS'
        + ('  [FAIL present]' if pre_failed else '')
    )
    print(f'exit: {exit_code}\n')
    return exit_code


if __name__ == '__main__':
    raise SystemExit(main())
