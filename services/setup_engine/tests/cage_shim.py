"""Route the cage's `proc.run_once` through `subprocess.run`, which these tests fake.

`CageMachine.run` streams its `exec` client through `proc.run_once` (the idle and prompt stop);
a test scripting the container's answers as `subprocess.run` results keeps doing so with this.
"""

from __future__ import annotations

from unittest import mock

from setup_engine import cage as setup_cage


def _via_run(argv, **_kw):
    done = setup_cage.subprocess.run(argv, capture_output=True, text=True)
    return {
        'exit_code': done.returncode,
        'timed_out': False,
        'duration_s': 0.0,
        'output': (done.stdout or '') + (done.stderr or ''),
        'start_error': False,
        'stalled': '',
    }


def exec_through_run():
    return mock.patch.object(setup_cage.proc, 'run_once', _via_run)
