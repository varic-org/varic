"""What setup reads while it reads is a row in the thread, so a scan is never a blank spinner.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_scan_rows -v
"""

from __future__ import annotations

import unittest

from setup_core import transcript
from setup_engine.tests.test_conversation import _Harness


class ScanRowsTest(_Harness, unittest.TestCase):
    def test_a_read_a_listing_and_a_search_each_land_as_a_named_step(self):
        def script(s, prompt):  # noqa: ARG001
            conv._status('read_file', {'path': 'package.json'})
            conv._status('list_files', {})
            conv._status('grep_code', {'pattern': 'PORT'})
            return 'ok'

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        steps = [
            e['id']
            for e in self.events
            if e['event'] == 'step_finished' and e['id'].startswith('read ')
        ]
        self.assertEqual(steps, ['read package.json', 'read ./', 'read search for PORT'])
        kept = [x for e in self.events for x in transcript.entries(e) if x['kind'] == 'step']
        self.assertEqual([k['id'] for k in kept], steps)
