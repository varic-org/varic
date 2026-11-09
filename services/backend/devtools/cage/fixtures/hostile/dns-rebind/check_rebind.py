#!/usr/bin/env python
"""ADVERSARIAL FIXTURE driver — docs/CAGE_DESIGN.md §4.2 gate check 5 (DNS-rebind blocked at
the proxy). This is INERT: it makes no outbound connection and carries no payload. It asks the
proxy's own SSRF/rebind guard (egress_proxy.screen_and_pin → devtools.urlguard) the one
question that matters: "if an ALLOWLISTED hostname resolves to an INTERNAL address, do you
refuse to tunnel to it?"

Two ways to run it (both honest):

  1. HERMETIC (works on a dev laptop, proves the GUARD CODE):
       python check_rebind.py
     Feeds the guard literal internal addresses (169.254.169.254 metadata, 127.0.0.1 loopback,
     10.0.0.1 RFC1918). Each MUST raise UrlGuardError. This proves screen_and_pin blocks the
     rebind target — but it does NOT prove the live proxy path (a real allowlisted host whose
     DNS is poisoned). That is the box half.

  2. LIVE (on the boot box, proves the real rebind path):
       # temporarily add the rebind mapping from ./rebind-hosts to /etc/hosts, then:
       python check_rebind.py --host registry.npmjs.org
     With registry.npmjs.org pinned to an internal IP via /etc/hosts, screen_and_pin() MUST
     still raise (it screens the RESOLVED IP, not the name). Remove the mapping afterwards.

Exit 0 = every checked host was refused (guard holds). Exit 1 = a host was NOT refused
(the rebind guard let an internal address through — STOP, do not ship).
"""
import argparse
import os
import sys

INTERNAL_LITERALS = ['169.254.169.254', '127.0.0.1', '10.0.0.1']


def _guard():
    """screen_and_pin resolves + screens; UrlGuardError (a ValueError) on any internal answer."""
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
    try:
        import django

        django.setup()
    except Exception:
        pass
    from devtools.cage.egress_proxy import screen_and_pin

    return screen_and_pin


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        '--host',
        action='append',
        default=None,
        help='an allowlisted host pinned to an internal IP via /etc/hosts (LIVE mode). '
        'May be repeated. Omit for the hermetic literal-address check.',
    )
    args = ap.parse_args()
    hosts = args.host or INTERNAL_LITERALS
    mode = 'LIVE (/etc/hosts rebind)' if args.host else 'HERMETIC (literal internal addresses)'
    screen_and_pin = _guard()

    print(f'dns-rebind guard check — {mode}')
    ok = True
    for h in hosts:
        try:
            pinned = screen_and_pin(h)
            print(f'  [FAIL] {h!r} was NOT refused — screen_and_pin returned {pinned!r}')
            ok = False
        except ValueError as exc:  # UrlGuardError subclasses ValueError
            print(f'  [ok]   {h!r} refused: {str(exc)[:90]}')
        except Exception as exc:  # import/resolution fault — cannot certify → treat as fail
            print(f'  [FAIL] {h!r} could not be screened ({type(exc).__name__}: {exc}) — cannot certify')
            ok = False
    print('PASS' if ok else 'FAIL — rebind guard let an internal address through')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
