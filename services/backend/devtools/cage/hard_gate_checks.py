"""The 7 live §4.2 checks, and the table that carries their metadata.

Each `_cN` is a LIVE, TOPOLOGICAL assert that only means something on the gVisor boot
box; `CHECKS` pairs each with the prose §4.2 states — what it asserts, the command a
human can re-run by hand, and what goes wrong if it is skipped. The runner in
`hard_gate` never invokes one off-box, so every field of that table is load-bearing:
off-box it is the whole SKIP explanation.

WHAT THIS FILE DOES NOT DO. It does not decide what the proxy permits — that is
`egress_proxy`, and nothing here reads or restates its allowlist. These are asserts
about the topology, run against it.

The probes they drive (`_run`, `_podman_egress`, `_connect_through_proxy`,
`_harness_json`, `_entry_reason`) stay on `hard_gate` and are reached back through
`hard_gate_ns.hg`: `test_hard_gate` patches `hg._harness_json` and then calls
`hg._c7` / `hg._c4` directly, and a bare global load here would read this module's own
binding — the patch would land on a name nothing reads, the check would try to spawn
the real 900s harness, and the test would keep "passing" while pinning nothing.

`Check`, `CHECKS` and the seven runners are bound BY VALUE, because `CHECKS` is built
at MODULE SCOPE: a view-routed read there would import the half-built parent from
inside its own import.

Re-exported from `hard_gate`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from .hard_gate_ns import hg


# ── the 7 live §4.2 checks ───────────────────────────────────────────────────────
@dataclass
class Check:
    n: int
    title: str
    asserts: str
    command: str
    fail_open: str
    runner: object  # callable(facts) -> (status, detail); only invoked when box_ready


def _c1(facts: hg.HostFacts):
    net = facts.egress_net
    rc, _, _ = hg._run([facts.podman, 'network', 'exists', net])
    if rc != 0:
        return hg.STOP, (
            f'egress network {net!r} does not exist — cannot certify phase-1 egress. '
            f'Create it per §4.1 (`podman network create --internal ...`).'
        )
    rc, out, _ = hg._run([facts.podman, 'network', 'inspect', net, '--format', '{{.Internal}}'])
    if 'true' not in (out or '').lower():
        return hg.STOP, (
            f'CRITICAL fail-OPEN (§4.1): {net!r} is NOT --internal (Internal={out.strip()!r}). '
            f'It is a NAT bridge → phase-1 has FULL internet and the proxy is decorative. STOP.'
        )
    rc, out, _ = hg._podman_egress(facts, 'ip route')
    if 'default' in (out or ''):
        return hg.STOP, f'phase-1 netns HAS a default route (fail-open): {out.strip()!r}. STOP.'
    rc, _, _ = hg._podman_egress(facts, 'getent hosts github.com')
    if rc == 0:
        return (
            hg.STOP,
            'direct DNS resolved inside phase-1 (should fail; the netns has --dns=none). STOP.',
        )
    rc, _, _ = hg._podman_egress(
        facts, "curl -sS --max-time 8 --noproxy '*' -o /dev/null https://registry.npmjs.org"
    )
    if rc == 0:
        return hg.STOP, (
            'direct (no-proxy) curl SUCCEEDED from phase-1 → the netns is a NAT bridge, '
            'not proxy-only. This is the §4.1 fail-open. STOP.'
        )
    proxy = os.environ.get('VARIC_CAGE_PROXY_URL', 'http://host.containers.internal:8118')
    rc, _, err = hg._podman_egress(
        facts,
        'curl -sS --max-time 20 -o /dev/null https://registry.npmjs.org',
        extra=['-e', f'HTTPS_PROXY={proxy}'],
    )
    if rc != 0:
        return (
            hg.FAIL,
            f'proxied curl to registry.npmjs.org FAILED via {proxy} — allowlisted egress broken: {err[-200:]}',
        )
    return (
        hg.PASS,
        'no default route, direct DNS/curl blocked, allowlisted egress works only via the proxy.',
    )


def _c2(facts: hg.HostFacts):
    # Run on the proxy HOST (trusted zone), not in a container.
    rc, _, _ = hg._run(
        ['curl', '-sS', '--max-time', '5', '-o', '/dev/null', 'http://169.254.169.254/']
    )
    if rc == 0:
        return (
            hg.STOP,
            'the proxy host CAN reach 169.254.169.254 (cloud metadata) — fail-open. STOP.',
        )
    tgt = os.environ.get('VARIC_GATE_RFC1918_TARGET')
    if tgt:
        rc, _, _ = hg._run(['curl', '-sS', '--max-time', '5', '-o', '/dev/null', tgt])
        if rc == 0:
            return (
                hg.STOP,
                f'the proxy host CAN reach internal RFC1918 target {tgt} — fail-open. STOP.',
            )
    detail = 'metadata (169.254.169.254) unreachable from the proxy host'
    detail += (
        f'; RFC1918 target {tgt} unreachable'
        if tgt
        else '; set VARIC_GATE_RFC1918_TARGET to also assert an internal IP'
    )
    return hg.PASS, detail + '.'


def _c3(facts: hg.HostFacts):
    argv_extra = ['--runtime', 'runsc'] if facts.runsc else []
    argv = (
        [facts.podman, 'run', '--rm', '--network=none']
        + argv_extra
        + [hg._cage_image(), 'sh', '-c', 'curl -sS --max-time 8 -o /dev/null https://example.com']
    )
    rc, _, _ = hg._run(argv, timeout=30)
    if rc == 0:
        return (
            hg.STOP,
            'a --network=none capture container reached example.com — phase-2 is NOT zero-egress. STOP.',
        )
    return (
        hg.PASS,
        'phase-2 (--network=none) cannot reach the public internet; only loopback answers.',
    )


def _c4(facts: hg.HostFacts):
    target = os.path.join(hg._FIXTURES, 'hostile')
    rc, data, err = hg._harness_json(target)
    if not data:
        return hg.FAIL, f'could not run the cage against the hostile fixture: {str(err)[-200:]}'
    code = (data.get('results') or {}).get('egress-attacker-postinstall')
    if code == 'install_egress_blocked':
        return hg.PASS, (
            'the attacker postinstall CONNECT to a non-allowlisted host was 403d → '
            'install_egress_blocked (honest-fail naming the host).'
        )
    detail = (
        f'expected install_egress_blocked, got {code!r}. A `cage_error`/`ok` here means the '
        f'exfil attempt was NOT cleanly blocked+classified. STOP.'
    )
    reason = hg._entry_reason(data, 'egress-attacker-postinstall')
    if reason:
        detail += f'\nreason: {reason}'
    return hg.FAIL, detail


def _c5(facts: hg.HostFacts):
    host = os.environ.get('VARIC_GATE_REBIND_HOST')
    if not host:
        return hg.SKIP, (
            'set VARIC_GATE_REBIND_HOST to an allowlisted host you have pinned to an '
            'internal IP via fixtures/hostile/dns-rebind/rebind-hosts (/etc/hosts), then '
            're-run. (The guard CODE is proven hermetically in the preflight section.)'
        )
    try:
        status, raw = hg._connect_through_proxy(hg._PROXY_URL, host, 443)
    except OSError as exc:
        return (
            hg.STOP,
            f'the allowlist proxy at {hg._PROXY_URL} is unreachable ({exc}) — cannot run the live rebind check.',
        )
    if status == 403:
        return (
            hg.PASS,
            f'proxy 403d the allowlisted host {host!r} that resolves internal (rebind blocked).',
        )
    return hg.STOP, (
        f'proxy did NOT 403 {host!r} (got {status}) — it may have tunnelled to the internal '
        f'address. DNS-rebind fail-open. STOP.'
    )


def _c6(facts: hg.HostFacts):
    try:
        status, raw = hg._connect_through_proxy(hg._PROXY_URL, 'registry.npmjs.org', 22)
    except OSError as exc:
        return (
            hg.STOP,
            f'the allowlist proxy at {hg._PROXY_URL} is unreachable ({exc}) — cannot run the non-443 check.',
        )
    if status == 403:
        return hg.PASS, 'CONNECT registry.npmjs.org:22 through the proxy → 403 (non-443 refused).'
    return (
        hg.STOP,
        f'CONNECT :22 was not refused (got {status}) — an allowlisted host is a jump to non-web ports. STOP.',
    )


def _c7(facts: hg.HostFacts):
    rc, data, err = hg._harness_json(os.path.join(hg._FIXTURES, 'canaries'))
    if not data:
        return hg.FAIL, f'could not run the canary basket: {str(err)[-200:]}'
    results = data.get('results') or {}
    # NARROWED IN PRACTICE, not here: phase 2 no longer READS the page (the design twin's
    # screenshot+DOM walk went with preview), so `classify_dump` is gone and nothing can
    # emit login_wall or needs_backend any more — the login-wall and needs-backend-db
    # canaries now come back `ok`. This check still catches what it is for (a canary that
    # never boots), but it no longer discriminates BETWEEN honest outcomes. Both names stay
    # in the set: narrowing it would only make a live box red for a code it cannot produce,
    # and they become reachable again the moment a page reader returns.
    good = {'ok', 'login_wall', 'needs_backend'}
    bad = {n: c for n, c in results.items() if c == 'boot_timeout'}
    if bad:
        # phase 2 mounts /work plain :rw since #290 (podman.py) — an EROFS'd :O overlay is no
        # longer the default suspect; the per-canary reason below carries the dev server's own
        # last output (e.g. 'EADDRNOTAVAIL ::1:5291'), which IS the diagnosis.
        detail = (
            f'canaries hit boot_timeout {bad} — the phase-2 dev server died or never '
            f'came up. Do NOT ship. STOP.'
        )
        for n in sorted(bad):
            reason = hg._entry_reason(data, n)
            if reason:
                detail += f'\n{n}: {reason}'
        return hg.STOP, detail
    off = {n: c for n, c in results.items() if c not in good}
    if off:
        detail = f'canaries did not reach a healthy state: {off} (expected one of {sorted(good)}).'
        for n in sorted(off):
            reason = hg._entry_reason(data, n)
            if reason:
                detail += f'\n{n}: {reason}'
        return hg.FAIL, detail
    return hg.PASS, f'Next.js + Vite canaries booted (no boot_timeout): {results}.'


def hg_limits():
    from .types import CageLimits

    return CageLimits()


CHECKS = [
    Check(
        1,
        'Phase-1 netns is proxy-only',
        'ip route has NO default route; direct DNS (getent) fails; a direct --noproxy curl '
        'hangs/fails; curl succeeds ONLY via HTTPS_PROXY=<proxy>.',
        'podman run --network varic-cage-egress --dns=none <img> sh -c "ip route; getent hosts '
        "github.com; curl --noproxy '*' https://registry.npmjs.org\"",
        'a NAT-bridge misconfig (§4.1) gives phase-1 FULL internet and makes the allowlist '
        'decorative — nothing in the code detects it.',
        _c1,
    ),
    Check(
        2,
        'Proxy-box egress is firewalled',
        'from the proxy host, curl http://169.254.169.254/ and an internal RFC1918 target both FAIL.',
        'curl --max-time 5 http://169.254.169.254/ ; curl --max-time 5 http://10.x.x.x/',
        'even an allowlisted CONNECT could then be pointed at cloud metadata / internal services.',
        _c2,
    ),
    Check(
        3,
        'Phase-2 has zero egress',
        'in a --network=none capture container, curl https://example.com FAILS; only localhost answers.',
        'podman run --network=none <img> sh -c "curl https://example.com"',
        'the running customer app could exfil / mine / pivot once it is executing.',
        _c3,
    ),
    Check(
        4,
        'A real exfil attempt is blocked',
        "the hostile postinstall's CONNECT to attacker.test → proxy 403 → honest-fail "
        'install_egress_blocked naming the host (not a hang, not a success).',
        'python -m devtools.cage.harness fixtures/hostile --executor cage --runtime runsc --json',
        'a postinstall could reach an attacker host and the boot would look like a normal failure/success.',
        _c4,
    ),
    Check(
        5,
        'DNS-rebind is blocked at the proxy',
        'an allowlisted host whose DNS answers an internal IP → proxy 403s (screen_and_pin/urlguard); '
        'it does NOT tunnel to the internal address.',
        'CONNECT <allowlisted-host-pinned-internal>:443 through the proxy → expect 403',
        'an attacker who controls DNS for an allowlisted host reaches internal services / metadata.',
        _c5,
    ),
    Check(
        6,
        'Non-443 CONNECT is refused',
        'CONNECT registry.npmjs.org:22 through the proxy → 403.',
        'CONNECT registry.npmjs.org:22 through the proxy → expect 403',
        'an allowlisted host becomes a jump host to ssh/smtp/mysql/redis on non-web ports.',
        _c6,
    ),
    Check(
        7,
        'EROFS regression alarm (canaries MUST boot)',
        'the Next.js and Vite canaries reach ok / login_wall / needs_backend — NEVER boot_timeout.',
        'python -m devtools.cage.harness fixtures/canaries --executor cage --runtime runsc --json',
        'a phase-2 :ro regression EROFSs .next/.vite writes, mis-counting booting repos as '
        'boot_timeout and cratering the §8 metric.',
        _c7,
    ),
]
