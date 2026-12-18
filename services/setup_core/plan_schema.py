"""What is admissible, for the two things that still ask.

This module was the v1 plan contract -- a JSON Schema the planner was given, and a parser that
refused anything inadmissible before it could reach an executor. The planner was deleted on
2026-09-20 having never produced a working setup, and with it went `parse_plan`, `parse_fix`,
both schemas and the placeholder checks.

Two rules outlived the shape they were written for, because they were never about it:

* **`looks_like_a_secret_value`** -- a VALUE where only a NAME belongs. `setup_core.store`
  refuses to record anything matching it, which is the guard that keeps a connection string
  with a password in it out of a file on disk.
* **`_check_predicate`** -- what makes an end check admissible, including the Phase-0 lesson
  that `http_ok` must say what the page CONTAINS, because a status on its own is satisfied by
  the app's own error page. `orchestrator.setup_agent` runs every end check the agent proposes
  through it.

The detector is deliberately blunt. A false positive costs a person one confusing refusal; a
false negative writes their credential into a file. It is tuned to the first.
"""

from __future__ import annotations

import re

from setup_core.model import Predicate
from setup_core.vocab import (
    CMD_EXIT_ZERO,
    EXIT_ZERO,
    FILE_EXISTS,
    HTTP_OK,
    LOGIN_OK,
    PORT_FREE,
    PORT_LISTENING,
    PREDICATE_KINDS,
)

_SECRET_SHAPED = re.compile(
    r'(?:^|[=:\s])(?:'
    r'sk-[A-Za-z0-9_-]{16,}'
    r'|gh[pousr]_[A-Za-z0-9]{16,}'
    r'|xox[baprs]-[A-Za-z0-9-]{10,}'
    r'|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}'
    r'|postgres(?:ql)?://[^\s]*:[^\s@]+@'
    r'|(?:AKIA|ASIA)[A-Z0-9]{12,}'
    r')'
)
_ASSIGNED_SECRET = re.compile(
    # `password=$SETUP_TEST_PASSWORD` names a saved secret, it does not carry one.
    r'\b(password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)\b\s*=\s*'
    r'(?![\'"]?\$\{?[A-Za-z_][A-Za-z0-9_]*\}?(?:[\s\'"&;|]|$))\S+',
    re.I,
)


def looks_like_a_secret_value(text: str) -> bool:
    """True when a string appears to carry a credential rather than name one."""
    # A masked value (`setup_core.redact.MASK`) is the one thing that is certainly not one.
    text = str(text or '')
    # In an assignment the mask reads as a reference, so `"password=••••"` passes and
    # `password=••••abc` (only its start masked) does not (live 2026-12-18: a masked sign-in
    # refused a runbook).
    return bool(_SECRET_SHAPED.search(text.replace('••••', ''))
                or _ASSIGNED_SECRET.search(text.replace('••••', '${MASKED}')))  # fmt: skip


def _check_predicate(raw, where, problems):
    if raw is None:
        return None
    if not isinstance(raw, dict):
        problems.append(f'{where}: a predicate must be an object')
        return None
    kind = raw.get('kind')
    if kind not in PREDICATE_KINDS:
        problems.append(f'{where}: unknown predicate kind {kind!r}')
        return None
    if kind == HTTP_OK:
        if not raw.get('url'):
            problems.append(f'{where}: http_ok needs a url')
        if not raw.get('contains'):
            problems.append(
                f'{where}: http_ok must say what the page contains — a status on its own is '
                f"satisfied by the app's own error page"
            )
    if kind == LOGIN_OK:
        for key in ('then_url', 'contains'):
            if not raw.get(key):
                problems.append(f'{where}: login_ok needs {key}')
        if not raw.get('login_url') and not raw.get('api_login_url'):
            problems.append(f'{where}: login_ok needs login_url (a sign-in form) or api_login_url')
    if kind in (PORT_LISTENING, PORT_FREE) and not raw.get('port'):
        problems.append(f'{where}: {kind} needs a port')
    if kind == FILE_EXISTS and not raw.get('path'):
        problems.append(f'{where}: file_exists needs a path')
    if kind == CMD_EXIT_ZERO:
        argv = raw.get('argv')
        if not isinstance(argv, list) or not argv:
            problems.append(f'{where}: cmd_exit_zero needs an argv list')
    if kind == EXIT_ZERO and where.endswith('end_predicate'):
        problems.append(
            'end_predicate: exit_zero cannot prove a project works — it only repeats that a '
            'command succeeded'
        )
    return Predicate.from_dict(raw)
