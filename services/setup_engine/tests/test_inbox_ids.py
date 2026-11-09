"""An ask id names ONE question across the whole conversation, not per run: a thread rebuilt from
the transcript keys answers by id, and two runs that both said `ask-1` folded one's answer onto
the other's question -- the open question vanished and an old answer appeared twice (real box).

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_inbox_ids -v
"""

import unittest

from setup_engine.home_harness import isolate_home
from setup_engine.inbox import Inbox


class AskIdTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_two_runs_never_hand_out_the_same_ask_id(self):
        ids = []
        for _ in range(2):
            inbox = Inbox(
                lambda ev: ids.append(ev['ask']['id']) if ev['event'] == 'needs_you' else None,
                hold_s=0,
            )
            inbox.ask('Which port?')
        self.assertEqual(len(set(ids)), 2, ids)


class StopLetsGoOfAHeldAskTest(unittest.TestCase):
    """An ask holds its tool call up to two minutes for the answer. A Stop must not wait that
    out: the run's teardown sat behind it."""

    def setUp(self):
        isolate_home(self)

    def test_a_stop_releases_the_hold_at_once(self):
        import threading
        import time

        cancel = threading.Event()
        inbox = Inbox(hold_s=120, cancel=cancel)
        threading.Timer(0.2, cancel.set).start()
        started = time.monotonic()
        self.assertIsNone(inbox.ask('Which port?'))
        self.assertLess(time.monotonic() - started, 2.5)
