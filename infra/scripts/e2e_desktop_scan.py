"""The rulebook-scan half of `e2e_desktop_backend.py`: a personal project's rulebook is learned
from the folder as it is, and nothing in the folder changes.

Not run on its own -- the driver boots the server and calls `scan_leaves_the_folder_alone`
and `killed_scan_is_requeued` with what it already holds.

The folder is put on a FEATURE branch with a stash, a staged edit, an unstaged edit and an
untracked file. `snapshot` is taken before the runner starts and after the rulebook is
`ready`, and every line of it must be identical: what git says, the bytes of `.git/config`
and `.git/info/exclude`, one hash over the working tree and one over everything in `.git`.
"""

import hashlib
import os
import signal
import sqlite3
import time

import e2e_kit as base

RULEBOOK = '## tests\\n\\n### location\\n\\nTests live beside the code. Evidence: README.md'

# Spliced into the stub `claude`: started the way the runner starts its auditor (read tools
# only), it writes down its flags and where it ran, optionally holds (so the runner can be
# killed mid-scan), prints a rulebook between the markers, and touches nothing.
STUB_AUDITOR = (
    'case " $* " in *" --tools Read,Grep,Glob "*)\n'
    '  { pwd; for a in "$@"; do case "$a" in --*|Read,Grep,Glob) echo "$a";; esac; done; }'
    ' > "$E2E_SCAN_SAW"\n'
    '  if [ -n "${E2E_SCAN_HOLD:-}" ]; then sleep 300; fi\n'
    '  echo \'{"type":"assistant","message":{"content":[{"type":"text","text":'
    f'"<<<RULEBOOK>>>\\n{RULEBOOK}\\n<<<END>>>"}}]}}}}\'\n'
    '  echo \'{"type":"result","total_cost_usd":0.0,"num_turns":1}\'\n'
    '  exit 0;;\n'
    'esac\n'
)


def work_in_progress(repo, git):
    """Leave the folder the way a person mid-task leaves it."""
    git('checkout', '-q', '-b', 'feature/wip')
    _write(repo, 'feature.txt', 'feature\n')
    git('add', '-A')
    git('commit', '-q', '-m', 'on the branch')
    _write(repo, 'README.md', 'seed\nput away\n')
    git('stash', 'push', '-q', '-m', 'put away')
    _write(repo, 'feature.txt', 'feature\nstaged, not committed\n')
    git('add', 'feature.txt')
    _write(repo, 'README.md', 'seed\nedited, not committed\n')
    _write(repo, 'untracked.txt', 'new, never added\n')


def _write(repo, name, text):
    with open(os.path.join(repo, name), 'w') as f:
        f.write(text)


def _sha(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def _tree_sha(root, skip=()):
    """One hash over every path under `root`: its name, its mode and its bytes."""
    digest = hashlib.sha256()
    for here, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in skip)
        for name in sorted(names):
            path = os.path.join(here, name)
            st = os.lstat(path)
            digest.update(f'{os.path.relpath(path, root)}\0{st.st_mode:o}\0'.encode())
            digest.update(
                os.readlink(path).encode() if os.path.islink(path) else _sha(path).encode()
            )
    return digest.hexdigest()


def snapshot(repo, git) -> dict:
    """Read-only: `--no-optional-locks` keeps `status` from rewriting `.git/index`."""
    dot = os.path.join(repo, '.git')
    return {
        'git status --porcelain': git('--no-optional-locks', 'status', '--porcelain'),
        'current branch': git('symbolic-ref', '--short', 'HEAD'),
        'HEAD': git('rev-parse', 'HEAD'),
        'git stash list': git('stash', 'list'),
        '.git/config sha256': _sha(os.path.join(dot, 'config')),
        '.git/info/exclude sha256': _sha(os.path.join(dot, 'info', 'exclude')),
        'working tree sha256': _tree_sha(repo, skip=('.git',)),
        'everything under .git sha256': _tree_sha(dot),
    }


def same(when, before, after):
    for name, was in before.items():
        now = after[name]
        base.check(
            f'{when}: {name} unchanged', now == was, f'\n    before: {was!r}\n    after:  {now!r}'
        )
        print(f'          {name}: {now!r}')


def rulebook(api, pid) -> dict:
    s, body = api.call('GET', f'/projects/{pid}/rulebook/')
    return body if s == 200 else {}


def wait_state(api, pid, wanted, budget_s, runner=None) -> dict:
    deadline, body = time.time() + budget_s, {}
    while time.time() < deadline and (runner is None or runner.poll() is None):
        body = rulebook(api, pid)
        if body.get('scan_state') == wanted:
            break
        time.sleep(0.5)
    return body


def stop(runner, sig=signal.SIGTERM) -> str:
    """End the runner and everything it started (it has its own process group)."""
    try:
        os.killpg(runner.pid, sig)
    except ProcessLookupError:
        pass
    try:
        return runner.communicate(timeout=15)[0]
    except Exception:
        os.killpg(runner.pid, signal.SIGKILL)
        return runner.communicate()[0]


def scan_leaves_the_folder_alone(api, pid, repo, git, start_runner, saw, budget_s):
    print('\n== Rulebook scan of the folder as it is (feature branch, uncommitted work) ==')
    s, ready = api.call('GET', f'/projects/{pid}/readiness/')
    steps = {x['key']: x for x in ready['steps']} if s == 200 else {}
    base.check(
        'GET /readiness/ -> 200, a folder step where a team project has its box',
        list(steps) == ['credentials', 'repo', 'rulebook', 'setup']
        and (steps['repo']['state'], steps['repo']['detail']) == ('done', repo)
        and ready['box'] is None,
        f'{s} {ready}',
    )
    base.check(
        'the rulebook is pending and the checklist says it will start on its own',
        rulebook(api, pid).get('scan_state') == 'pending'
        and steps['rulebook']['state'] == 'queued',
        f'{steps.get("rulebook")}',
    )
    before = snapshot(repo, git)
    base.check('the folder is on the feature branch', before['current branch'] == 'feature/wip')

    runner = start_runner({})
    body = wait_state(api, pid, 'ready', budget_s, runner)
    s, pane = api.call('GET', f'/projects/{pid}/runner/')
    base.check(
        'GET /runner/ -> up, from the runner polling on this computer',
        s == 200 and pane['up'] and pane['status_label'] == 'Running on this computer',
        f'{s} {pane}',
    )
    out = stop(runner)
    base.check(
        f'rulebook scan_state == ready within {budget_s}s, holding what the auditor wrote',
        body.get('scan_state') == 'ready' and '### location' in (body.get('system_md') or ''),
        f'{body.get("scan_state")} {body.get("scan_error")!r}',
    )
    if body.get('scan_state') != 'ready':
        print('---- runner output (last 40 lines) ----')
        print('\n'.join(out.splitlines()[-40:]))
    seen = open(saw).read().split('\n') if os.path.exists(saw) else ['']
    base.check(
        'the auditor ran in the folder with read tools only and none of its hooks',
        seen[0] == repo and 'Read,Grep,Glob' in seen and '--safe-mode' in seen,
        f'{seen}',
    )
    same('after the scan', before, snapshot(repo, git))
    return before


def killed_scan_is_requeued(api, pid, repo, git, start_runner, db, before, budget_s):
    print('\n== kill -9 the runner mid-scan: the lease runs out and the scan is queued again ==')
    s, body = api.call('POST', f'/projects/{pid}/rulebook/rescan/')
    base.check(
        'POST /rulebook/rescan/ -> pending (no GitHub connected, none asked for)',
        s == 200 and body.get('scan_state') == 'pending',
        f'{s} {body}',
    )
    runner = start_runner({'E2E_SCAN_HOLD': '1'})
    held = wait_state(api, pid, 'scanning', budget_s, runner).get('scan_state')
    base.check('the runner claimed it: scan_state == scanning', held == 'scanning', f'{held}')
    stop(runner, signal.SIGKILL)
    base.check(
        'runner killed with SIGKILL; the scan still says scanning',
        runner.poll() == -signal.SIGKILL and rulebook(api, pid).get('scan_state') == 'scanning',
    )
    con = sqlite3.connect(db, timeout=30)
    with con:
        con.execute(
            'UPDATE devtools_projectrulebook SET scan_lease_expires_at = ? WHERE project_id = ?',
            ('2000-01-01 00:00:00', pid),
        )
    con.close()
    started = time.monotonic()
    body = wait_state(api, pid, 'pending', budget_s)
    base.check(
        f'lease shortened -> back to pending within one scheduler tick ({budget_s}s)',
        body.get('scan_state') == 'pending' and 're-queued' in (body.get('scan_error') or ''),
        f'{body.get("scan_state")} {body.get("scan_error")!r}',
    )
    print(f'          (pending again {time.monotonic() - started:.1f}s after the lease ran out)')
    same('after the killed scan', before, snapshot(repo, git))
