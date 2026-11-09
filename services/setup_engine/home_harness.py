"""Test harness: what a setup test that spawns commands may touch.

A setup test drives the REAL shell, and the shell runs real commands. On 2026-09-29 a red-phase
test ran an agent-written script against the developer's real HOME. So:

- `isolate_home(test)` points HOME, XDG_* and TMPDIR at a per-test temp dir for the whole test:
  every command a `LocalMachine` spawns inherits it (`LocalMachine.PASSTHROUGH`).
- `RecordingMachine` is a `LocalMachine` that NEVER executes: `run`/`start` record the argv and
  answer as a harmless command would. A safety test (classify, grants, consent, script scan)
  drives the shell over one and asserts on the verdict and the record, never on a side effect.

Beside the source, not in `tests/`, by the repo's rule for harnesses (`*_harness.py`).
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from unittest import mock

from setup_engine.local import LocalMachine

_HOME_VARS = ('XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME')


def isolate_home(test) -> str:
    """A temp HOME (and XDG dirs, TMPDIR) for the rest of `test`. Returns it."""
    home = tempfile.mkdtemp(prefix='varic-test-home-')
    test.addCleanup(shutil.rmtree, home, True)
    # TMPDIR apart from HOME: the sandbox lets a command write its TMPDIR.
    tmp = tempfile.mkdtemp(prefix='varic-test-tmp-')
    test.addCleanup(shutil.rmtree, tmp, True)
    values = {'HOME': home, 'TMPDIR': tmp}
    values.update({name: os.path.join(home, name.lower()) for name in _HOME_VARS})
    for path in values.values():
        os.makedirs(path, exist_ok=True)
    patch = mock.patch.dict(os.environ, values)
    patch.start()
    test.addCleanup(patch.stop)
    return home


def isolate_module_home() -> str:
    """`isolate_home` for a whole test module: use as `setUpModule = isolate_module_home`."""

    class _Module:
        addCleanup = staticmethod(unittest.addModuleCleanup)

    return isolate_home(_Module)


class _Never:
    pid = 0

    def output(self):
        return ''

    def alive(self):
        return False

    def exit_code(self):
        return 0

    def stop(self):
        pass


class RecordingMachine(LocalMachine):
    """Runs nothing. `ran` is every argv the shell tried to execute."""

    def __init__(self, root: str, **kw):
        super().__init__(root, **kw)
        self.ran: list = []

    def run(self, argv, *, cwd, timeout_s, **_kw):  # noqa: ARG002
        self.ran.append(list(argv))
        return {'exit_code': 0, 'output': '', 'duration_s': 0.0}

    def start(self, argv, *, cwd, **_kw):  # noqa: ARG002
        self.ran.append(list(argv))
        return _Never()
