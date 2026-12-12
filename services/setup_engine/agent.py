"""Setup v2 capture: an agent with a shell, behind Varic's wall.

The v1 loop had the model write a plan BLIND and Varic execute it. It never once succeeded
in real use -- placeholders nothing set, ports it could not know, checks that could never
pass -- because it asked the model to predict what one execution would have shown. Here
the model runs things, reads what happened and adjusts, which is what it is good at.

What stays with Varic, and why it is not the model's to decide:

- **Every command goes through `setup_core.classify`.** RUN goes; STOP is refused with the
  reason; ASK is put to the person (or refused, when nobody is there). The wall holds when the
  model is wrong, so it cannot be the model's judgement (R372).
- **"Working" is Varic's verdict.** The agent proposes the end check; `setup_core.predicates`
  evaluates it. An agent that says "it works" when a page loads has verified nothing -- Phase 0
  caught a 200 with the whole sign-in dead.
- **It works in a throwaway worktree**, never the person's checkout (D3). A half-finished run
  leaves nothing behind.

The shell reaches the SDK through the `sources` seam -- the same duck-typed runtime the owned
MCP client uses -- so nothing in `llm_core` changes and the harness's default-deny hook still
gates every call.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading

from setup_core import predicates
from setup_core.model import Predicate
from setup_core.plan_schema import _check_predicate
from setup_core.predicates_login import ON_THE_BOX, login_wall
from setup_engine.llm import (  # noqa: F401  (re-export)
    PlannerUnavailable,
    setup_model,
)

log = logging.getLogger(__name__)


_RESULT_RE = re.compile(r'```setup-result\s*(\{.*?\})\s*```', re.DOTALL)


_REBUILT = {'node_modules', '.venv', 'venv', 'dist', 'build', '.next', 'target'}


def _rebuilt(repo: str):
    """`copytree`'s ignore: folders an install or build makes again, unless git tracks files
    in one -- then it is the project's source (`marvin-icons/build/index.mjs`)."""
    r = subprocess.run(
        ['git', '-C', repo, 'ls-files', '-z'], capture_output=True, text=True, timeout=60
    )
    tracked = set()
    for rel in r.stdout.split('\0') if r.returncode == 0 else []:
        while '/' in rel:
            rel = rel.rsplit('/', 1)[0]
            tracked.add(rel)

    def ignore(src, names):
        here = os.path.relpath(src, repo)
        return {
            n for n in names
            if n in _REBUILT and os.path.normpath(os.path.join(here, n)) not in tracked
        }  # fmt: skip

    return ignore


class _Workspace:
    """A throwaway copy of the repo. Git worktree when it can be, copy when not. `root`: a box
    passes its workspace root -- under `PrivateTmp=yes` a /tmp dir reaches docker as an empty
    one, since the daemon resolves bind mounts in the HOST's /tmp (real box, 2026-09-27)."""

    def __init__(self, repo: str, root: str | None = None):
        self.repo = os.path.abspath(repo)
        self.path = tempfile.mkdtemp(prefix='varic-setup-', dir=root)
        self._worktree = False
        # A FILE `.git` too: a box checks a project out as a worktree of its mirror, and a
        # copy instead dropped the project's own `build/` (marvin-icons, 2026-12-12).
        if os.path.exists(os.path.join(self.repo, '.git')):
            r = subprocess.run(
                ['git', 'worktree', 'add', '--detach', self.path, 'HEAD'],
                cwd=self.repo,
                capture_output=True,
                text=True,
                timeout=120,
            )
            self._worktree = r.returncode == 0
            if not self._worktree:
                log.warning('setup: worktree failed (%s); copying instead', r.stderr.strip())
        if not self._worktree:
            shutil.rmtree(self.path, ignore_errors=True)
            shutil.copytree(
                self.repo,
                self.path,
                symlinks=True,
                ignore=_rebuilt(self.repo),
            )

    def close(self) -> None:
        """Delete the directory, then let git forget it. Never `git worktree remove`.

        `remove` READS the worktree's `.git` file to find the gitdir it is unregistering,
        and by now untrusted code has run in that directory -- in the cage it has it
        read-write. A `.git` swapped for a directory carrying `core.fsmonitor` is executed by
        the git that reads it, on the host, as this user. `prune` runs in the clone and only
        drops registrations whose directory is gone.
        """
        # Moved aside first, so git forgets it at once and a Stop does not wait on deleting a
        # half-gigabyte node_modules; the delete runs behind.
        trash = self.path + _TRASH
        try:
            os.rename(self.path, trash)
        except OSError:
            trash = self.path
        if self._worktree:
            subprocess.run(
                ['git', '-C', self.repo, 'worktree', 'prune'],
                capture_output=True,
                timeout=120,
            )
        threading.Thread(
            target=shutil.rmtree, args=(trash, True), daemon=True, name='setup-ws-delete'
        ).start()


_PREFIX = 'varic-setup-'
_TRASH = '.trash'


def prune_leftovers(repo: str) -> list:
    """Setup worktrees a run left registered in `repo` because the app was quit or killed
    under it: deleted, and git told. Ours only -- named `varic-setup-*` in this machine's temp
    folder -- and only when no run is live in it. Returns the paths removed.

    The registration is read from the person's repository, never from the leftover's `.git`,
    for `_Workspace.close`'s reason."""
    try:
        listed = subprocess.run(
            ['git', '-C', repo, 'worktree', 'list', '--porcelain'],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if listed.returncode != 0:
        return []
    tmp = os.path.realpath(tempfile.gettempdir())
    gone = []
    for line in listed.stdout.splitlines():
        path = line[len('worktree ') :] if line.startswith('worktree ') else ''
        real = os.path.realpath(path) if path else ''
        if real and os.path.dirname(real) == tmp and os.path.basename(real).startswith(_PREFIX):
            shutil.rmtree(real, ignore_errors=True)
            gone.append(path)
    for name in os.listdir(tmp):
        if name.startswith(_PREFIX) and name.endswith(_TRASH):
            shutil.rmtree(os.path.join(tmp, name), ignore_errors=True)
    if gone:
        subprocess.run(['git', '-C', repo, 'worktree', 'prune'], capture_output=True, timeout=120)
    return gone


def parse_result(text: str) -> tuple[str, dict, list]:
    """`(runbook_markdown, result_dict, problems)` from the agent's final answer."""
    problems: list = []
    match = None
    for match in _RESULT_RE.finditer(text or ''):
        pass
    if match is None:
        return (text or '').strip(), {}, ['the answer has no ```setup-result block']
    runbook = (text[: match.start()]).strip()
    # The runbook is a document, not a transcript. Whatever the model said to itself before
    # its first heading ("Perfect! Now I'll create the runbook") is cut.
    heading = re.search(r'^# ', runbook, re.MULTILINE)
    if heading:
        runbook = runbook[heading.start() :]
    try:
        result = json.loads(match.group(1))
    except ValueError as exc:
        return runbook, {}, [f'setup-result is not valid JSON: {exc}']
    # BLOCKED is an answer, not a malformed one. A project that needs Node 22 on a machine
    # with Node 20, or a database binary nobody installed, cannot be set up by anyone without
    # a decision only a person can make -- and saying so precisely is more useful than any
    # amount of retrying. Found in the blind sweep, where two honest refusals were reported
    # as "the agent's answer was refused" because they carried no end check.
    if str(result.get('blocked_by') or '').strip():
        return runbook, result, problems
    checks = result.get('end_check')
    if not isinstance(checks, list) or not checks:
        problems.append('setup-result.end_check must be a non-empty list')
    else:
        for i, raw in enumerate(checks):
            _check_predicate(raw, f'end_check[{i}]', problems)
            if not isinstance(raw, dict) or raw.get('kind') not in ('exit_zero', 'cmd_exit_zero'):
                continue
            # Succeeding is not working -- the ban was once matched on the literal string
            # `exit_zero`, so `cmd_exit_zero` with argv ["true"] sailed through and bought a
            # fully verified green with no evidence the app runs at all. The project's own
            # tests passing IS evidence, so that one command is the exception.
            if raw.get('kind') == 'cmd_exit_zero' and is_test_run(raw.get('argv')):
                # Normalised here so native, cage and replay all read it: a suite outlives
                # the 10s every other predicate gets.
                raw['timeout_s'] = raw.get('timeout_s') or TEST_RUN_TIMEOUT_S
                continue
            problems.append(
                f'end_check[{i}]: {raw.get("kind")} cannot prove a project works -- it only '
                'repeats that a command succeeded. The one command accepted is a cmd_exit_zero '
                "running the project's own tests as a plain argv (pytest, python3 -m unittest, "
                'npm test, go test, cargo test, make test, ...), never a shell string or '
                'anything chained after it'
            )
    invented = result.get('invented')
    if invented is not None and not isinstance(invented, list):
        problems.append('setup-result.invented must be a list')
    return runbook, result, problems


_WRAPPERS = (('uv', 'run'), ('poetry', 'run'), ('pipenv', 'run'), ('hatch', 'run'))
_TEST_RUNS = {
    ('python', '-m', 'pytest'),
    ('python', '-m', 'unittest'),
    ('pytest',),
    ('npm', 'test'),
    ('npm', 'run', 'test'),
    ('pnpm', 'test'),
    ('pnpm', 'run', 'test'),
    ('yarn', 'test'),
    ('yarn', 'run', 'test'),
    ('npx', 'vitest'),
    ('npx', 'jest'),
    ('go', 'test'),
    ('cargo', 'test'),
    ('make', 'test'),
    ('make', 'check'),
    ('mvn', 'test'),
    ('gradle', 'test'),
    ('gradlew', 'test'),
    ('bundle', 'exec', 'rspec'),
    ('rspec',),
    ('mix', 'test'),
    ('dotnet', 'test'),
    ('phpunit',),
    ('tox',),
    ('nox',),
    ('deno', 'test'),
    ('bun', 'test'),
}
_SHELL_TOKENS = ('|', '||', '&', '&&', ';')


TEST_RUN_TIMEOUT_S = 300

_NO_RUN_FLAGS = frozenset(
    {
        '--collect-only',
        '--listTests',
        '--setup-plan',
        '--setup-only',
        '--co',
        '--help',
        '-h',
        '--version',
        '-V',
        '--list',
        '--list-tests',
        '--dry-run',
        '-n0',
    }
)


def is_test_run(argv) -> bool:
    """True when `argv` runs the project's tests and nothing else. A plain argv only: a shell
    string could chain `|| true` and mask a failure, and the wall asks about it anyway."""
    if not isinstance(argv, list) or not argv:
        return False
    args = [str(a) for a in argv]
    if any(a in _SHELL_TOKENS for a in args):
        return False
    if os.path.basename(args[0]) == 'env':
        args = args[1:]
        while args and re.match(r'^\w+=', args[0]):
            args = args[1:]
    if args and tuple(args[:2]) in _WRAPPERS:
        args = args[2:]
    if not args:
        return False
    head = re.sub(r'^python3(\.\d+)?$', 'python', os.path.basename(args[0]))
    words = (head, *args[1:])
    # Flags that make a runner list, describe or skip instead of running: green, no tests run.
    if any(a in _NO_RUN_FLAGS or a.startswith('--collect-only') for a in args[1:]):
        return False
    if any(a.startswith('-D') and 'skip' in a.lower() for a in args[1:]):
        return False
    if _runs_nothing(args[1:]):
        return False
    return any(words[: len(run)] == run for run in _TEST_RUNS)


def _runs_nothing(args: list) -> bool:
    """`go test -run ^$` (or `-run=^$`, `-test.run`): a filter that matches no test."""
    for i, a in enumerate(args):
        name, eq, value = a.partition('=')
        if name not in ('-run', '-test.run', '--run'):
            continue
        if not eq:
            value = args[i + 1] if i + 1 < len(args) else ''
        if value.strip('\'"') == '^$':
            return True
    return False


_WEAK_PATHS = ('health', 'ping', 'status', 'ready', 'live')


def weak_check(checks) -> str:
    """A sentence when every check only asks whether something is alive, else ''.

    Not a refusal: an API-only service may genuinely have nothing else to ask. But a notes app
    with sign-in that is proven by `/healthcheck` has been proven to be a process, not an app,
    and the person reading the result deserves to know which they got.
    """
    if not checks:
        return ''
    # A login check asks the page past the login: as real a question as any url.
    urls = [
        str(c.get('url') or c.get('then_url'))
        for c in checks
        if isinstance(c, dict) and (c.get('url') or c.get('then_url'))
    ]
    if not urls:
        # A test run is the accepted evidence for a project with no server.
        if any(isinstance(c, dict) and is_test_run(c.get('argv')) for c in checks):
            return ''
        # Nothing addresses the app at all -- a file that exists, a port that answers. That
        # is never proof that a SERVER works, so say so rather than staying silent.
        return (
            'nothing in this check asks the app for anything -- it may be right for a tool '
            'that has no server, and it is not evidence that one works'
        )
    if all(any(w in u.lower() for w in _WEAK_PATHS) for u in urls):
        return (
            'the only check is a liveness route; it proves a process answers, not that the '
            'app does what it is for'
        )
    return ''


#: Predicate kinds that ask the FILESYSTEM or the PROCESS TABLE, so they answer about the
#: machine they run on. On the cage plane they would answer about the host -- which has none
#: of the runtimes the cage exists to supply, and none of its processes. `cmd_exit_zero` is
#: not one: it runs inside the container (`machine.run`), the way `http_ok` fetches there,
#: so a project with no server can still prove itself with its own test command.
_MACHINE_BOUND = ('file_exists', 'port_listening', 'port_free')


def _judge(
    res: dict, problems: list, cwd: str, emit, machine=None, wait_s=None, env=None
) -> tuple[bool, list]:
    """Varic's verdict on the agent's proposed end check. Never the agent's own.

    `wait_s` is how long a failing waitable check may be retried for; None is the ordinary
    sixty-second budget, because a dev server binds its port seconds after the last step
    returns. A STOPPED run passes 0: it is asking whether the app is up, it is not asking
    anything to come up -- the shell has refused every command since the flag was set, so
    nothing new can arrive, and the wait only holds the claim open for another minute. The
    same distinction `setup_replay.health` already makes.

    `http_ok` is asked ON THE MACHINE THE COMMANDS RAN ON: this laptop natively, the
    container through `machine.fetch` -- no host port is published, so the host asking was a
    guaranteed miss blamed on the project (real box, 2026-09-27). `cmd_exit_zero` likewise
    runs through `machine.run`. Every other kind asks the HOST's filesystem or process table, which on the cage plane is the wrong machine: rather
    than measure that and call it a verdict, such a check is refused by name.
    """
    if problems or not res.get('end_check'):
        # A blocked answer carries no end check and is not a failure to evaluate -- indexing
        # it here crashed the whole run on the first repo that legitimately said "you need
        # Node 22 first".
        return False, []
    if machine is not None:
        wrong = [
            str(c.get('kind'))
            for c in res['end_check']
            if isinstance(c, dict) and c.get('kind') in _MACHINE_BOUND
        ]
        if wrong:
            detail = (
                f'{", ".join(sorted(set(wrong)))} asks about the machine it runs on, and the '
                'commands ran inside a container -- varic will not answer it from the host '
                'and call that a verdict. Check the app over http, or with a command '
                '(cmd_exit_zero) that varic runs inside the container.'
            )
            emit({'event': 'end_check', 'passed': False, 'detail': detail})
            return False, [{'kind': wrong[0], 'passed': False, 'detail': detail}]
    preds = [Predicate.from_dict(p) for p in res['end_check']]

    # A dev server binds its port seconds after the last step returns, so the end check
    # WAITS rather than glancing once (predicates.WAIT_FOR_SERVICE_S). Say so while it
    # happens: a silent minute is indistinguishable from a hang, and the previous silence
    # is what made "did not answer" read as a network fault instead of a race.
    def _waiting(elapsed_s: int, budget_s: int, pending: int) -> None:
        emit(
            {
                'event': 'end_check_waiting',
                'elapsed_s': elapsed_s,
                'budget_s': budget_s,
                'detail': (
                    f'waiting for the app to come up — {pending} check'
                    f'{"s" if pending != 1 else ""} still unanswered ({elapsed_s}s of {budget_s}s)'
                ),
            }
        )

    end_passed, details = predicates.evaluate_all(
        preds,
        cwd=cwd,
        on_wait=_waiting,
        wait_s=predicates.WAIT_FOR_SERVICE_S if wait_s is None else wait_s,
        fetch=getattr(machine, 'fetch', None),
        env=env,
        run=_runs_in(machine),
    )
    wall = _login_wall(res['end_check'], machine) if end_passed else None
    if wall:
        details.append(wall)
        end_passed = wall['passed']
    for d in details:
        emit({'event': 'end_check', 'passed': d['passed'], 'detail': d['detail']})
    return end_passed, details


def _runs_in(machine):
    """`cmd_exit_zero` asked of the container, from its workdir; None asks this machine."""
    if machine is None:
        return None

    def run(argv, timeout_s):
        done = machine.run(argv, cwd='', timeout_s=timeout_s)
        return done.get('exit_code'), done.get('output') or ''

    return run


def _login_wall(checks, machine) -> dict | None:
    """A passing check whose page is a login (R439 §7): reaching the login screen proves
    nothing behind it. On this machine that fails until a `login_ok` signs in past it; a box
    cannot sign in yet, so there it is partial."""
    checks = [c for c in checks if isinstance(c, dict)]
    if any(c.get('kind') == 'login_ok' for c in checks):
        return None
    for c in checks:
        if c.get('kind') != 'http_ok' or not c.get('url'):
            continue
        wall = login_wall(c['url'], getattr(machine, 'fetch', None))
        if not wall:
            continue
        if machine is not None:
            return {'kind': 'login_ok', 'passed': True, 'detail': wall, 'partial': ON_THE_BOX}
        return {
            'kind': 'login_ok',
            'passed': False,
            'detail': (
                f'{wall}: the app opens on a login, so reaching it proves nothing past it. Make '
                "a test login with make_test_login, create that account with the project's own "
                'command, and add a login_ok end check that signs in and fetches a page past it.'
            ),
        }
    return None


def _normalise_invented(raw) -> list:
    """Every shape a model might answer "what did you make up" in, as one list of dicts.

    A plain string is a perfectly natural answer and discarding it silently turned a PARTIAL
    run into a verified one -- the inversion R384 exists to prevent. But the fix for that
    iterated the value without checking it was a LIST, so `"invented": "API_KEY"` was walked
    character by character and produced seven made-up-value rows named A, P, I, _, K, E, Y.
    One honest answer became nonsense on the surface a person reads to decide whether to trust
    the run, which is worse than either the original bug or no answer at all.
    """
    if isinstance(raw, str):
        raw = [raw] if raw.strip() else []
    elif not isinstance(raw, list):
        raw = []
    out = []
    for item in raw:
        if isinstance(item, dict):
            out.append(item)
        elif isinstance(item, str) and item.strip():
            out.append({'name': item.strip(), 'why': ''})
    return out
