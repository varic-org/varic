"""The Mac-runnable preflight: hermetic asserts on the proxy-filter logic.

NOT the live gate. These exercise `egress_proxy`'s pure functions — CONNECT parsing,
exact-match allowlist, the non-443 refusal, the DNS-rebind guard — so they give real
PASS/FAIL on any host and catch a broken filter BEFORE anyone provisions the box. The
topological checks that need the box live in `hard_gate_checks`.

`egress_proxy` is imported INSIDE the function on purpose (unchanged from before the
split): the import needs the backend env, and its absence must SKIP with an
explanation rather than crash the runner.

Re-exported from `hard_gate`; reaches back through `hard_gate_ns.hg`.
"""

from __future__ import annotations

from .hard_gate_ns import hg


# ── preflight: pure proxy-filter logic (Mac-runnable; NOT the live gate) ──────────
def preflight() -> list[hg.Result]:
    """Hermetic asserts on the filter code the gate depends on. Real PASS/FAIL everywhere; a
    FAIL here means the code is broken before you even reach the box. NOT the topological gate."""
    out: list[hg.Result] = []
    try:
        from .egress_proxy import (
            BLOCK_SENTINEL,
            DEFAULT_ALLOWLIST,
            host_allowed,
            screen_and_pin,
            screen_connect,
        )
    except Exception as exc:
        return [
            hg.Result(
                0,
                'proxy-filter preflight',
                hg.SKIP,
                f'could not import egress_proxy ({type(exc).__name__}: {exc}); '
                f'run inside the backend env (DJANGO_SETTINGS_MODULE=config.settings).',
            )
        ]

    def add(title, ok, detail, supports=''):
        out.append(
            hg.Result(
                0,
                f'{title}{f"  (→ gate {supports})" if supports else ""}',
                hg.PASS if ok else hg.FAIL,
                detail,
            )
        )

    allowed, host, port, resp = screen_connect(
        'CONNECT registry.npmjs.org:22 HTTP/1.1', DEFAULT_ALLOWLIST
    )
    add(
        'non-443 CONNECT refused',
        (not allowed and port == 22 and b'403' in resp),
        f'screen_connect(:22) → allowed={allowed} status_in_resp={b"403" in resp}',
        'check 6',
    )

    allowed, host, port, resp = screen_connect(
        'CONNECT attacker.test:443 HTTP/1.1', DEFAULT_ALLOWLIST
    )
    add(
        'non-allowlisted host → 403 + sentinel',
        (not allowed and BLOCK_SENTINEL.encode() in resp),
        f'screen_connect(attacker.test) → allowed={allowed}, sentinel={BLOCK_SENTINEL.encode() in resp}',
        'check 4',
    )

    allowed, *_ = screen_connect('CONNECT registry.npmjs.org:443 HTTP/1.1', DEFAULT_ALLOWLIST)
    add('allowlisted host passes the filter', allowed, f'screen_connect(:443) → allowed={allowed}')

    add(
        'suffix-spoof host rejected',
        (
            not host_allowed('github.com.attacker.net', DEFAULT_ALLOWLIST)
            and not host_allowed('evil-github.com', DEFAULT_ALLOWLIST)
        ),
        'exact-match only: github.com.attacker.net / evil-github.com denied',
    )

    rebind_ok, bad = True, []
    for ip in ('169.254.169.254', '127.0.0.1', '10.0.0.1'):
        try:
            screen_and_pin(ip)
            rebind_ok = False
            bad.append(ip)
        except ValueError:
            pass
        except Exception as exc:
            rebind_ok = False
            bad.append(f'{ip}({type(exc).__name__})')
    add(
        'DNS-rebind guard blocks internal IPs',
        rebind_ok,
        'screen_and_pin refuses 169.254.169.254 / 127.0.0.1 / 10.0.0.1'
        if rebind_ok
        else f'NOT refused: {bad}',
        'check 5',
    )
    return out
