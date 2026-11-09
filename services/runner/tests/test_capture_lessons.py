"""`lessons.capture_lessons` — the half of the lesson loop that runs AFTER a ticket.

This file exists because the function became callable. It was a nested closure inside
`_implement_batch`, capturing ten variables, and the older guards (now in
`test_lessons_hints.py`, after the 2026-08-22 topic split of `test_lessons.py`)
said so in as many words: *"the full `_capture_lessons` closure isn't importable in
isolation"*, so they matched its SOURCE TEXT instead. A source match cannot tell a
renamed variable from a changed behaviour, and goes quiet the moment the code moves.

Reached as `main._lessons_mod` rather than imported directly: `lessons.py` binds
`main = sys.modules['runner.main']` at import time, so it cannot be imported before
main, and isort would sort it there.
"""

import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner import main  # noqa: E402


class _Resp:
    """Minimal stand-in for the lessons POST response."""

    status_code = 200

    @staticmethod
    def json():
        return {}


def _call(status='done', findings=None, **over):
    """Invoke capture_lessons with a workable default batch context."""
    kw = dict(
        reasoningbank_mode='on',
        rb_inject=False,
        rb_distill=True,
        distill_model='codex-mini',
        recalled_map={},
        job_for_ticket={},
        result_lock=threading.Lock(),
        claude_creds={'kind': 'codex'},
        base_url='http://x',
        headers={},
    )
    kw.update(over)
    return main._lessons_mod.capture_lessons(
        'T-1',
        {'agent': 'codezilla', 'title': 't'},
        status,
        None,
        findings or [],
        'a transcript',
        **kw,
    )


def _posted(**over):
    """Run capture_lessons with one distilled lesson and return the POSTed body."""
    sent = {}

    def fake_post(url, json=None, **k):
        sent.update(json or {})
        return _Resp()

    lesson = {'kind': 'avoid', 'title': 't', 'body': 'b', 'tags': []}
    with mock.patch.object(main, '_distill_lessons', lambda *a, **k: [lesson]):
        with mock.patch.object(main._lessons_mod.requests, 'post', fake_post):
            _call(**over)
    return sent


class CaptureLessonsTest(unittest.TestCase):
    def test_distill_receives_the_run_scoped_model(self):
        """A Codex-pinned project spending an Anthropic credential is the bug this
        guards. Previously pinned by matching the call's source text."""
        seen = {}

        def fake_distill(ticket, status, files, notes, findings, tail, model, creds):
            seen['model'], seen['creds'] = model, creds
            return []

        with mock.patch.object(main, '_distill_lessons', fake_distill):
            with mock.patch.object(main._lessons_mod.requests, 'post', lambda *a, **k: _Resp()):
                _call()
        self.assertEqual(seen.get('model'), 'codex-mini')
        self.assertEqual(seen.get('creds'), {'kind': 'codex'})

    def test_distill_is_skipped_when_the_flag_is_off(self):
        """`rb_distill` folds in 'this provider has no cheap model we can name' — off
        means skip, never reach for a vendor the project did not choose."""
        called = []
        with mock.patch.object(main, '_distill_lessons', lambda *a, **k: called.append(1) or []):
            with mock.patch.object(main._lessons_mod.requests, 'post', lambda *a, **k: _Resp()):
                _call(rb_distill=False)
        self.assertEqual(called, [], '_distill_lessons ran with rb_distill off')

    def test_a_failing_post_does_not_raise(self):
        """Fail-soft by contract: a lessons POST that dies must not fail the ticket
        that produced it."""

        def boom(*a, **k):
            raise RuntimeError('server down')

        with mock.patch.object(main, '_distill_lessons', lambda *a, **k: []):
            with mock.patch.object(main._lessons_mod.requests, 'post', boom):
                try:
                    _call()
                except RuntimeError:
                    self.fail('capture_lessons raised instead of failing soft')


class CleanCreditTest(unittest.TestCase):
    """`clean` is the ReasoningBank's reinforcement signal, and it used to be earned by
    SILENCE: status 'done' plus an empty findings list. A review that timed out, errored,
    or got a 401 back instead of a review leaves that list just as empty — so a run
    nothing had verified credited its recalled lessons as having helped."""

    def test_a_verified_clean_run_still_credits_the_lessons(self):
        self.assertIs(_posted()['clean'], True)

    def test_an_UNVERIFIED_run_is_not_clean(self):
        self.assertIs(
            _posted(verified=False)['clean'],
            False,
            'no reviewer reached a verdict, so nothing may be credited for the silence',
        )

    def test_unverified_still_captures_the_lessons_it_learned(self):
        # Not-clean is a statement about CREDIT, not about capture: the run happened and
        # what it taught is still worth storing.
        self.assertTrue(_posted(verified=False).get('lessons'))

    def test_findings_and_a_blocked_status_each_still_defeat_clean_on_their_own(self):
        self.assertIs(_posted(status='blocked')['clean'], False)
        self.assertIs(_posted(findings=['a real finding'])['clean'], False)


if __name__ == '__main__':
    unittest.main()
