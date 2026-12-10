"""What setup is doing right now, read off the run with no model (R733).

The box builds it on every progress post and the server keeps the latest, so a page can show
"Running · `npm install` · 4 done · 6m · 9m left" and answer "what's the status?" itself instead
of waiting for the agent to reach its next tool call. The command text is the shell's masked
step id, never raw argv.
"""

from __future__ import annotations

import time


def snapshot(conv) -> dict | None:
    """The run as it stands, or None before its shell opened."""
    shell = conv.shell
    now = time.monotonic()
    if shell is None:
        # Runtimes installing before the first turn: "Installing Ruby 3.1.4 (compiling, …)",
        # not a silent "Reading the repo…" for five minutes (F8).
        doing = getattr(conv, 'installing', '')
        if not doing:
            return None
        spent = int(now - conv.installing_at)
        return {'state': 'working', 'command': doing, 'command_s': spent, 'done': 0, 'failed': 0,
                'last_failed': '', 'questions': 0, 'elapsed_s': spent, 'left_s': None}  # fmt: skip
    current = shell.current
    ran = [e for e in list(shell.log) if 'exit_code' in e or e.get('background')]
    failed = [e for e in ran if e.get('exit_code') not in (None, 0)]
    budget = shell.budget
    return {
        'state': conv.state,
        'command': current[0] if current else '',
        'command_s': int(now - current[1]) if current else 0,
        'done': len(ran) - len(failed),
        'failed': len(failed),
        'last_failed': shell._step_id(failed[-1]['argv']) if failed else '',
        'questions': len(conv.inbox.pending()),
        'elapsed_s': int(now - shell.began),
        'left_s': None if budget is None else max(0, int(budget.run_s - budget.spent())),
    }
