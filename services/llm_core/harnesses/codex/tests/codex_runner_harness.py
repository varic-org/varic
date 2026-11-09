"""Shared fixtures for the `test_codex_runner_*` family.

A LEAF: it imports nothing from its own family, so no sibling can form a cycle,
and it is deliberately not named `test_*` so discovery never collects it.

Everything here replays the RECORDED fixtures (verbatim codex-cli 0.144.5 stdout,
the same ones test_codex_events uses) through a faked Popen: no network, no real
codex spawn, and no hand-written happy-path JSONL beyond the minimal
failure/edge lines a real CLI can be made to emit.
"""

import io
import os
import sys
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE)))))
from llm_core import codex_runner  # noqa: E402
from llm_core.harnesses.codex.events import CodexStream  # noqa: E402

FIX = os.path.join(HERE, 'fixtures')


def fixture(name):
    with open(os.path.join(FIX, name), encoding='utf-8') as f:
        return f.read()


def decoded(name):
    """The decoder's own reading of a fixture — the runner must agree with it."""
    s = CodexStream()
    for line in fixture(name).splitlines(keepends=True):
        s.feed(line)
    return s


class FakeProject:
    def __init__(self, codex_auth='{"auth_mode": "chatgpt", "tokens": {}}'):
        self.codex_auth = codex_auth


class FakePopen:
    """Popen stand-in whose stdout is a canned body. Captures argv/env/stdin so
    the tests can assert on the SPAWN, which is where every codex contract
    (the `--`, the jail env, DEVNULL stdin) actually lives."""

    last = None
    _body = ''
    _exit = 0

    def __init__(
        self,
        argv,
        stdin=None,
        stdout=None,
        stderr=None,
        text=None,
        encoding=None,
        errors=None,
        bufsize=None,
        env=None,
        cwd=None,
    ):
        # encoding/errors mirror the REAL Popen signature (the runner pins
        # encoding='utf-8' so a non-UTF-8 locale can't crash the reader thread);
        # a fake narrower than the thing it replaces fails on the fix itself.
        FakePopen.last = self
        self.argv = argv
        self.stdin_arg = stdin
        self.env = env
        self.cwd = cwd
        self.stdout = io.StringIO(self._body)
        self.returncode = None
        self.killed = False

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = self._exit
        return self.returncode

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


def fake_popen(body, exit_code=0):
    return type('FakePopenCase', (FakePopen,), {'_body': body, '_exit': exit_code})


def patched(body, exit_code=0):
    return mock.patch.object(codex_runner.subprocess, 'Popen', fake_popen(body, exit_code))


def collect_status():
    statuses = []
    return statuses, lambda name, payload: statuses.append((name, payload))
