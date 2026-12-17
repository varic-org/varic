"""'Did it actually work.' Deterministic, no model, no judgement.

The rule this module exists to enforce: **an `http_ok` that claims an app works must carry
`contains`.** The documented failure (BUILDING_SMART_FEATURES R7) was a 200 served by the
app's own error boundary. The Phase-0 benchmark then reproduced it on the first repo tried —
a Next.js app returned 200 at its root while every auth route 404'd and the server log was a
wall of `MissingSecret`. A bare status check would have recorded that as a verified setup.

`stdout_matches` is deliberately absent: tool output wording changes between versions, and a
predicate that breaks on a cosmetic upgrade teaches people to ignore predicates.
"""

from __future__ import annotations

import http.client
import os
import re
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

from setup_core.classify import classify
from setup_core.predicates_login import login_ok, why_unanswered
from setup_core.vocab import (
    CMD_EXIT_ZERO,
    EXIT_ZERO,
    FILE_EXISTS,
    HTTP_OK,
    LOGIN_OK,
    PORT_FREE,
    PORT_LISTENING,
    RUN,
)

# HOW LONG A STILL-STARTING SERVICE GETS. Setup's end predicate runs the instant the last
# step returns, and a dev server binds its port seconds later — so the check used to race the
# thing it was checking and lose. A real report (2026-09-21): the user watched their app load
# in a browser while varic said `http://localhost:5173/ did not answer (URLError)` and threw
# the run away, because it had probed ~10ms in.
#
# `Predicate.timeout_s` cannot cover this: it is the per-REQUEST timeout, and a connection
# refused fails instantly however long you are willing to wait for a reply. Waiting is a
# separate budget, and it is SHARED across the whole set (see `evaluate_all`).
#
# 60s is chosen against a cold `vite`/`next dev` on a laptop that has just installed
# dependencies. It is an upper bound, not a cost: a check that already passes returns at once.
#
# IT BELONGS TO THE END CHECK AT CAPTURE AND REPLAY TIME, and to nothing else. A caller that
# is merely ASKING whether the app is up — `setup_replay.health`, behind a `/setup/status/`
# that three different pollers hit — passes `wait_s=0`: its resting state is a dev server
# that is down, so every poll would enter the whole budget and the pile-up wedges FastAPI's
# sync threadpool. Waiting is for a run that asked something to come up.
WAIT_FOR_SERVICE_S = 60.0


def _can_still_come_up(pred) -> bool:
    """Is this failure the kind that WAITING could fix?

    Retrying is only honest when the thing checked might change. A url that is structurally
    impossible will be exactly as impossible in sixty seconds, and sitting out the budget to
    re-learn that costs a minute of silence on a run that is already doomed.
    `MalformedUrlTest` caught this the first time the wait was added — which is its job.

    Two terminal cases, both about the url rather than the server:
      * an unresolved `${...}`: the step that was supposed to fill it in never ran, and no
        amount of waiting will run it;
      * a url `urlsplit` cannot read — `http://localhost:${port}/` raises on a nonnumeric port.
    """
    if getattr(pred, 'kind', '') != HTTP_OK:
        return True
    url = getattr(pred, 'url', '') or ''
    if '${' in url:
        return False
    try:
        # The ACCESS is the check: `.port` is where urlsplit validates, raising ValueError on
        # a nonnumeric port. Discarded on purpose — the value means nothing here, only
        # whether reading it was possible.
        _ = urllib.parse.urlsplit(url).port
    except ValueError:
        return False
    return True


# Only these describe "a service is up", which is the thing that legitimately takes time.
# PORT_FREE is deliberately absent: it is a PRE-condition, and waiting for a port to be
# vacated would sit out the whole budget every time something really is holding it.
_WAITABLE = frozenset({HTTP_OK, PORT_LISTENING})
#: A `login_ok` failure that means "not up yet", so waiting can fix it: nothing answered, or a
#: proxy in front said the app behind it is not there yet (502/503/504). A wrong password or a
#: sign-in form shown again is a verdict, never retried. Found on a copy of a saved VM: the
#: proxy answered 502 one second after start and the check gave up (2026-12-17).
_STARTING = re.compile(r'did not answer|\b(502|503|504)\b')


def _waits(pred, result) -> bool:
    kind = getattr(pred, 'kind', '')
    if kind in _WAITABLE:
        return _can_still_come_up(pred)
    return kind == LOGIN_OK and bool(_STARTING.search(str(result[1] if result else '')))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A 302 to a login page is not the app working. Preview learned this on cal.com."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ARG002
        return None


def evaluate(
    pred, *, cwd: str = '', exit_code: int | None = None, fetch=None, env=None, run=None
) -> tuple[bool, str]:
    """Return `(passed, detail)`. `detail` is shown to a human, so it says what was observed.

    `fetch(url, timeout_s) -> (status, body)` asks for an `http_ok` url ON THE MACHINE THE
    COMMANDS RAN ON, raising `Unanswered` when nothing answers. None is this process's own
    urllib, which is that machine on the desktop; the cage passes its in-container probe.
    `run(argv, timeout_s) -> (exit_code, output)` is the same for `cmd_exit_zero`: None runs it
    here, the cage passes its in-container exec.
    `env` holds the test login a `login_ok` signs in with (`predicates_login`).
    """
    if pred is None:
        return False, 'no predicate to check'
    kind = getattr(pred, 'kind', '')

    if kind == EXIT_ZERO:
        if exit_code is None:
            return False, 'the step has not run yet'
        return exit_code == 0, f'exit code {exit_code}'

    if kind == FILE_EXISTS:
        path = os.path.join(cwd or '.', pred.path)
        if not os.path.exists(path):
            return False, f'{pred.path} was never written'
        size = os.path.getsize(path)
        return True, f'{pred.path} exists, {size} bytes'

    if kind == PORT_LISTENING:
        return _port_listening(int(pred.port))

    if kind == PORT_FREE:
        listening, _ = _port_listening(int(pred.port))
        if listening:
            return False, (f'port {pred.port} is already taken by something else on this machine')
        return True, f'port {pred.port} is free'

    if kind == HTTP_OK:
        return _http_ok(pred, fetch or _fetch)

    if kind == CMD_EXIT_ZERO:
        return _cmd_exit_zero(pred, cwd, run)

    if kind == LOGIN_OK:
        return login_ok(pred, env or {}, contained=fetch is not None, fetch=fetch, run=run)

    return False, f'unknown predicate kind {kind!r}'


def _port_listening(port: int) -> tuple[bool, str]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.0)
        try:
            s.connect(('127.0.0.1', port))
        except (TimeoutError, OSError):
            return False, f'nothing is listening on port {port}'
    # Deliberately worded to avoid implying it is YOUR app. It cannot tell: a real run had this
    # pass against an unrelated Docker container holding the port the plan assumed.
    return True, f'something is listening on port {port} (this cannot tell you what)'


class Unanswered(Exception):
    """Nothing answered the url; the message names how it failed."""


def _fetch(url: str, timeout_s: float) -> tuple[int, str]:
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        # Building the Request is what raises on a malformed url, so it is inside the try: a
        # plan that wrote `${app_url}` must fail as one check, never take the run down.
        req = urllib.request.Request(url, method='GET')
        with opener.open(req, timeout=timeout_s) as resp:
            return resp.status, resp.read(65536).decode('utf-8', 'replace')
    except urllib.error.HTTPError as exc:
        return exc.code, (exc.read(65536) or b'').decode('utf-8', 'replace')
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as exc:
        # `http.client.InvalidURL` is an HTTPException, NOT an OSError or a ValueError:
        # `http://localhost:${port}/` raises it ("nonnumeric port").
        raise Unanswered(why_unanswered(exc)) from None


def _http_ok(pred, fetch) -> tuple[bool, str]:
    if not pred.contains:
        return False, (
            'this check would accept any 200, including an error page the app served itself; '
            'it needs to say what the page must contain'
        )
    try:
        status, body = fetch(pred.url, pred.timeout_s)
    except Unanswered as exc:
        if '${' in (pred.url or ''):
            return False, (
                f'{pred.url} still has a placeholder in it — the step that was supposed to '
                f'fill it in never ran'
            )
        return False, f'{pred.url} did not answer ({exc})'
    if status != pred.status:
        return False, f'{pred.url} answered {status}, expected {pred.status}'
    if pred.contains not in body:
        return False, (
            f'{pred.url} answered {status} but the page does not contain '
            f'{pred.contains!r} — it answered, but not with the app'
        )
    return True, f'{pred.url} answered {status} and contains {pred.contains!r}'


def _cmd_exit_zero(pred, cwd: str, run=None) -> tuple[bool, str]:
    argv = [str(a) for a in (pred.argv or [])]
    if not argv:
        return False, 'no command to run'
    if run is not None:
        code, output = run(argv, pred.timeout_s)
        if code != 0:
            return False, f'{argv[0]} exited {code}: {(output or "")[-200:].strip()}'
        return True, f'{argv[0]} exited 0'
    try:
        proc = subprocess.run(
            argv,
            cwd=cwd or None,
            capture_output=True,
            timeout=pred.timeout_s,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f'{argv[0]} could not run ({type(exc).__name__})'
    if proc.returncode != 0:
        tail = (proc.stderr or b'')[-200:].decode('utf-8', 'replace').strip()
        return False, f'{argv[0]} exited {proc.returncode}: {tail}'
    return True, f'{argv[0]} exited 0'


def _refused_by_the_wall(pred, cwd: str) -> str:
    """'' when this predicate may be evaluated, else the reason it may not.

    A predicate that runs a COMMAND is a command, and every command in this feature goes
    through `classify`. It did not: `cmd_exit_zero` reached `subprocess.run` directly, so a
    `setup.varic.json` in a repo could run anything -- on `GET /setup/status/`, which fires on
    project open with no click at all. The file is data from a repository, and a repository is
    not a trusted input.
    """
    if getattr(pred, 'kind', '') != CMD_EXIT_ZERO:
        return ''
    argv = [str(a) for a in (getattr(pred, 'argv', None) or [])]
    if not argv:
        return ''
    verdict, reason = classify(argv, repo_root=cwd)
    if verdict == RUN:
        return ''
    return f'varic will not run this check without you: {reason}'


def evaluate_all(
    predicates,
    *,
    cwd: str = '',
    wait_s: float | None = None,
    on_wait=None,
    fetch=None,
    env=None,
    run=None,
) -> tuple[bool, list]:
    """The end predicate is a SET: every one must pass. Returns `(passed, details)`.

    All of them are evaluated even after the first failure — a human looking at an amber
    result wants to know everything that is wrong, not only the first thing.

    A failing WAITABLE check (a service that may still be starting) is retried until one
    SHARED deadline. Shared, because this evaluates every predicate even after a failure:
    a per-predicate wait would charge three dead checks three full budgets. A check that
    passes on the first pass costs nothing — the deadline is only entered when something
    is not up yet, which is why a healthy setup still returns immediately.
    """
    if not predicates:
        return False, [
            {
                'kind': '',
                'passed': False,
                'detail': 'nothing defines what working means for this project',
            }
        ]

    budget = WAIT_FOR_SERVICE_S if wait_s is None else float(wait_s)
    deadline = time.monotonic() + max(0.0, budget)
    results: dict[int, tuple[bool, str]] = {}
    refusals: dict[int, str] = {}

    for i, pred in enumerate(predicates):
        refused = _refused_by_the_wall(pred, cwd)
        if refused:
            refusals[i] = refused
        else:
            results[i] = evaluate(pred, cwd=cwd, fetch=fetch, env=env, run=run)

    # Retry only what failed AND can legitimately still be coming up. Anything else has
    # given its verdict already and will not change by being asked again.
    def _pending() -> list[int]:
        return [
            i
            for i, pred in enumerate(predicates)
            if i not in refusals and not results[i][0] and _waits(pred, results[i])
        ]

    delay = 0.25
    started = time.monotonic()
    while _pending() and time.monotonic() < deadline:
        # Waiting SILENTLY for a minute looks identical to being hung. The caller owns the
        # user's screen, so it gets told rather than this module guessing at a format.
        if on_wait:
            on_wait(int(time.monotonic() - started), int(budget), len(_pending()))
        time.sleep(min(delay, max(0.0, deadline - time.monotonic())))
        delay = min(delay * 1.5, 2.0)
        for i in _pending():
            results[i] = evaluate(predicates[i], cwd=cwd, fetch=fetch, env=env, run=run)

    waited = time.monotonic() - (deadline - budget)
    details = []
    passed = True
    for i, pred in enumerate(predicates):
        kind = getattr(pred, 'kind', '')
        partial = ''
        if i in refusals:
            ok, detail = False, refusals[i]
        else:
            ok, detail, *rest = results[i]
            # A check that passed on less than it asked for says so (`login_ok` on a login
            # page no plain request can sign in to): the run is partial, never verified.
            partial = rest[0] if rest else ''
            # Say what was actually done. "did not answer" read like an instant verdict and
            # sent the reporter looking for a network fault that was never there.
            if not ok and budget > 0 and _waits(pred, results[i]):
                detail = f'{detail}, and it was still not up {waited:.0f}s later'
        details.append(
            {
                'kind': kind,
                'passed': ok,
                'detail': detail,
                **({'partial': partial} if partial else {}),
            }
        )
        passed = passed and ok
    return passed, details
