"""Stop ends the conversation within seconds, whatever it is doing.

Run 3 measured 65 s after "Done" and 4 m 42 s with a question open and nothing running: the
thread said "stopping" while the run tore itself down -- the model session's disconnect (up to
35 s), each service's TERM grace -- before it said stopped. Stop is the person's word; the
cleanup is ours and happens behind it.

The session here is slow on purpose: its `interrupt` and `close` take as long as a wedged CLI.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_stop_fast -v
"""

from __future__ import annotations

import threading
import time
import unittest

from setup_engine.tests.test_conversation import _Harness, _Session

#: The promise to the person, with the test's own scheduling slack inside it.
STOP_S = 5.0


class _SlowSession(_Session):
    close_s = 30

    def interrupt(self):
        time.sleep(8)

    def close(self):
        time.sleep(self.close_s)
        self.closed = True

    def kill(self):
        self.killed = True


class StopIsPrompt(_Harness, unittest.TestCase):
    def _conv(self, script, **kw):
        from unittest import mock

        from setup_engine import conversation

        def open_session(*, shell, on_round, on_tool, **_kw):
            self.sessions.append(_SlowSession(script, shell, on_round, on_tool))
            return self.sessions[-1]

        patch = mock.patch.object(conversation, 'open_session', side_effect=open_session)
        patch.start()
        self.addCleanup(patch.stop)
        kw.setdefault('hold_s', 120)
        return conversation.Conversation(self.repo, on_event=self._emit, **kw)

    def _stop_lands(self, conv, t):
        began = time.monotonic()
        conv.stop()
        self.assertLess(time.monotonic() - began, 1.0, 'Stop itself must not block')
        self._wait('stopped', timeout=STOP_S)
        t.join(STOP_S)
        self.assertFalse(t.is_alive(), 'the run did not let go')
        self.assertLess(time.monotonic() - began, STOP_S)

    def test_idle_after_done(self):
        conv = self._conv(lambda s, p: 'All set, nothing else to do.')
        t = self._start(conv, 'go')
        self._wait('done')
        self._stop_lands(conv, t)

    def test_waiting_on_a_held_question(self):
        def script(s, prompt):
            s.shell.call('ask_user', {'question': 'Which database?'})
            return 'Waiting.'

        conv = self._conv(script)
        t = self._start(conv, 'go')
        self._wait('needs_you')
        self._stop_lands(conv, t)

    def test_mid_model_turn(self):
        never = threading.Event()
        started = threading.Event()

        def script(s, prompt):
            started.set()
            never.wait(60)
            return ''

        conv = self._conv(script)
        t = self._start(conv, 'go')
        self.assertTrue(started.wait(5))
        self._stop_lands(conv, t)

    def test_mid_command(self):
        started = threading.Event()

        def script(s, prompt):
            started.set()
            s.shell.call('run', {'argv': ['sleep', '600']})
            return ''

        conv = self._conv(script)
        t = self._start(conv, 'go')
        self.assertTrue(started.wait(5))
        time.sleep(0.5)
        self._stop_lands(conv, t)

    def test_the_session_is_still_closed_behind_the_stop(self):
        conv = self._conv(lambda s, p: 'All set.')
        t = self._start(conv, 'go')
        self._wait('done')
        self.sessions[0].close_s = 2
        self._stop_lands(conv, t)
        self.assertFalse(self.sessions[0].closed)
        self._wait('torn_down', timeout=10)
        self.assertTrue(self.sessions[0].closed)

    def test_quitting_kills_the_model_cli_instead_of_waiting_on_its_disconnect(self):
        # Run 3: the setup `claude` outlived Cmd+Q by ~30 s, reparented to PID 1.
        conv = self._conv(lambda s, p: 'All set.')
        t = self._start(conv, 'go')
        self._wait('done')
        conv.quit()
        self.assertTrue(getattr(self.sessions[0], 'killed', False))
        t.join(STOP_S)
        self.assertFalse(t.is_alive())


if __name__ == '__main__':
    unittest.main()
