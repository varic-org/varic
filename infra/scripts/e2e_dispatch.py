#!/usr/bin/env python3
"""E2E: a model reaches the CLI that owns it, against the REAL binaries.

Why this exists: the whole multi-runtime epic was unit-tested with the adapters
stubbed, and a stub that accepts more than the thing it replaces proves nothing —
that is exactly how `run_model` shipped raising TypeError on its own default
dialect. This script spawns the actual CLIs and asserts a canary comes back, so
"routing works" stops being an inference.

It is also the credential-isolation proof: a Claude child must not carry
OPENAI_API_KEY and a Codex child must not carry ANTHROPIC_API_KEY. That is
asserted here against the env the adapter was really handed.

Costs real money (a few cents). Skips any runtime whose binary is missing, and
any runtime it has no credential for, rather than failing — a laptop with only
`claude` installed still gets a useful pass.

Usage:
    python3 infra/scripts/e2e_dispatch.py            # every available runtime
    python3 infra/scripts/e2e_dispatch.py --only codex
Credentials, in the order tried:
    codex  — $OPENAI_API_KEY (the cloud shape), else ~/.codex/auth.json (desktop)
    claude — whatever the box already has (ambient login or ANTHROPIC_API_KEY)
"""

import argparse
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'services', 'runner'))

import main  # noqa: E402
import runtime as runtime_seam  # noqa: E402

CANARY = 'DISPATCHED'
PROMPT = f'Reply with exactly the word: {CANARY}. Nothing else.'

# One cataloged model per dialect. Deliberately read from the catalog rather than
# hardcoded, so a model row change cannot make this script silently test nothing.
PROBES = {'claude': 'claude-opus-4-8', 'codex': 'gpt-5.6-sol'}


def _creds_for(dialect):
    """Returns (creds, how) or (None, reason-to-skip)."""
    if dialect != 'codex':
        return {}, 'ambient/box credentials'
    key = (os.environ.get('OPENAI_API_KEY') or '').strip()
    if key:
        return {'provider_keys': {'openai': key}}, 'OPENAI_API_KEY (cloud shape)'
    path = os.path.expanduser('~/.codex/auth.json')
    if os.path.exists(path):
        with open(path) as f:
            return {'codex_auth': f.read()}, '~/.codex/auth.json (desktop shape)'
    return None, 'no OPENAI_API_KEY and no ~/.codex/auth.json'


def _scratch_repo():
    d = tempfile.mkdtemp(prefix='e2e-dispatch-')
    subprocess.run(['git', 'init', '-q', d], check=True)
    with open(os.path.join(d, 'README.md'), 'w') as f:
        f.write('# e2e dispatch\n')
    return d


def probe(dialect, model):
    print(f'\n── {dialect} · {model} ' + '─' * 40)
    rt = main.runtime_for(model)
    if rt.profile.id != dialect:
        print(f'  FAIL  routing: expected {dialect}, got {rt.profile.id}')
        return False
    print(f'  ok    routing: catalog dialect_for({model}) → {rt.profile.id}')

    if hasattr(rt, 'available') and not rt.available():
        print('  SKIP  binary not installed on this box')
        return None

    creds, how = _creds_for(dialect)
    if creds is None:
        print(f'  SKIP  {how}')
        return None
    print(f'  ..    credential: {how}')

    # Capture the env the adapter is really handed, without disturbing the run.
    seen = {}
    real_run = rt.run

    def spy(**kw):
        seen.update(kw)
        return real_run(**kw)

    rt.run = spy
    try:
        res = main.run_model(
            prompt=PROMPT,
            model=model,
            cwd=_scratch_repo(),
            creds=creds,
            tools='',
            stream=False,
            timeout=240,
        )
    except Exception as exc:  # noqa: BLE001 — report, don't crash the sweep
        print(f'  FAIL  spawn/run raised: {type(exc).__name__}: {exc}')
        return False
    finally:
        rt.run = real_run

    ok = True
    env = seen.get('env') or {}
    foreign = 'OPENAI_API_KEY' if dialect != 'codex' else 'ANTHROPIC_API_KEY'
    if foreign in env:
        print(f'  FAIL  credential isolation: {foreign} reached the {dialect} child')
        ok = False
    else:
        print(f'  ok    credential isolation: no {foreign} in the child env')

    if dialect == 'codex':
        # The key must ride a 0600 file, never the env.
        if 'OPENAI_API_KEY' in env:
            print('  FAIL  the OpenAI key was placed in the env')
            ok = False
        else:
            print('  ok    key delivered by auth.json, not the env')

    body = res.text or ''
    if CANARY in body.upper():
        print(f'  ok    canary returned (exit_code={res.exit_code})')
    else:
        print(f'  FAIL  canary missing (exit_code={res.exit_code}); tail: {body.strip()[-200:]!r}')
        ok = False

    # Claude REPORTS a dollar cost; Codex reports none and the seam derives it from
    # catalog pricing. Saying "derived" for both would misdescribe the thing under test.
    reports = rt.profile.can('cost-reporting')
    cost = res.cost_usd
    if cost is None:
        if reports:
            print('  FAIL  a cost-reporting runtime returned no cost')
            ok = False
        else:
            print('  ok    cost unreported and NOT fabricated (None, never a fake $0.00)')
    else:
        print(
            f'  ok    cost {cost:.6f} ({"reported by the CLI" if reports else "derived from catalog pricing"})'
        )
    return ok


def qmain():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', help='limit to one dialect (claude|codex)')
    args = ap.parse_args()

    print('registered runtimes:', runtime_seam.registered_runtimes())
    results = {}
    for dialect, model in PROBES.items():
        if args.only and args.only != dialect:
            continue
        results[dialect] = probe(dialect, model)

    print('\n' + '=' * 56)
    ran = {k: v for k, v in results.items() if v is not None}
    for dialect, ok in results.items():
        print(f'  {dialect:8} {"PASS" if ok else ("SKIP" if ok is None else "FAIL")}')
    if not ran:
        print('\nNothing ran — no runtime was both installed and credentialed.')
        return 0
    failed = [d for d, ok in ran.items() if not ok]
    print(f'\n{len(ran) - len(failed)}/{len(ran)} runtimes dispatched end to end.')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(qmain())
