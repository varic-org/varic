"""The redactor that stands between a setup and a file.

This module used to own the v1 recipe file -- write it, read it back, forget it, and refuse
any recipe carrying a secret VALUE. The file went with the v1 planner on 2026-09-20; what a
person keeps now is the runbook and plan under `.varic/`, written by `orchestrator.setup_frames`.

The REFUSAL stayed, because it is the part that was never about the file format. A setup that
carries a secret value is a bug upstream, and quietly removing the evidence would hide it while
writing a record that no longer matches what ran. A test is not a guard; this is the guard.
"""

from __future__ import annotations

from setup_core.plan_schema import looks_like_a_secret_value


def offending_commands(commands, runbook: str = '') -> list:
    """Every secret VALUE in a recorded setup, so the writer refuses instead of scrubbing.

    `record_runbook` writes the raw command log, and the log comes from `SetupShell`, which
    appends argv with no redaction -- a connection string with a password in it landed in a
    file on disk. The runbook is checked too: the agent writes it, and it quotes what it ran.
    """
    found = []
    for i, entry in enumerate(commands or []):
        if not isinstance(entry, dict):
            continue
        where = ' '.join(str(a) for a in (entry.get('argv') or []))[:60] or f'command {i + 1}'
        for token in entry.get('argv') or []:
            if looks_like_a_secret_value(str(token)):
                found.append(f'{where!r} has an argument that looks like a secret value')
                break
        if looks_like_a_secret_value(str(entry.get('stdin') or '')):
            found.append(f'{where!r} feeds in something that looks like a secret value')
    for line in (runbook or '').splitlines():
        if looks_like_a_secret_value(line):
            found.append('the runbook has a line that looks like it carries a secret value')
            break
    return found


def is_uncommitted_change(repo_path: str) -> dict:  # noqa: ARG001
    """What to tell the user about the files we just wrote.

    Deliberately runs no git: `setup_core` runs no VCS commands at all (R376), so this reports
    the fact and lets the surface decide how to phrase it.
    """
    return {
        'committed': False,
        'note': 'this is an uncommitted change in your checkout — review it before you commit',
    }
