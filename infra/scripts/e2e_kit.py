"""What every `e2e_desktop_*.py` shares: the stub `claude`, the PASS/FAIL tally, a free port.

The stub makes a real commit, because the runner's outcome is git-authoritative. Its payload
carries its own pid, so EVERY `claude` invocation in a tier (pre-map, implementer, re-roll,
review) leaves a real diff -- a fixed payload makes the implementer's call a no-op after the
pre-map already committed it, and the runner correctly blocks the ticket with "no changes
produced".
"""

import os
import socket

# infra/scripts/e2e_kit.py -> up three: infra/scripts -> infra -> repo root.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FAKE_CLAUDE = """#!/usr/bin/env bash
set -e
echo '{"type":"assistant","message":{"content":[{"type":"text","text":"stub"}]}}'
git config user.email e2e@test.com 2>/dev/null || true
git config user.name  e2e-stub    2>/dev/null || true
printf 'hello from the e2e stub worker (call %s)\\n' "$$" > HELLO_E2E.txt
mkdir -p docs
printf 'e2e stub note (call %s)\\n' "$$" > docs/e2e_stub.md
git add -A
git commit -q -m "ticket: stub worker commit" || true
echo '{"type":"result","total_cost_usd":0.0,"num_turns":1}'
"""

PASS, FAIL = 0, 0


def check(label, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f'  \033[32mPASS\033[0m  {label}')
    else:
        FAIL += 1
        print(f'  \033[31mFAIL\033[0m  {label}  {detail}')


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def tested_server(api, pid, body, *, wait_s=120):
    """Press Test server for project `pid` and wait for the run (R552): `(run_id, page)`.
    A save stands on a finished run now (R553), so a journey that saves a server tests it
    first, as a person does."""
    import time

    s, started = api.call('POST', f'/projects/{pid}/endpoint/checks/', body)
    check('POST endpoint/checks/ starts a Test server run', s == 200, f'{s} {started}')
    run_id = started['run_id']
    end = time.monotonic() + wait_s
    while True:
        s, page = api.call('GET', f'/endpoint/checks/{run_id}/')
        if s != 200 or page.get('state') not in ('queued', 'running') or time.monotonic() > end:
            return run_id, page
        time.sleep(0.5)
