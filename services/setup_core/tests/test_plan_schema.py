"""The two rules that outlived the v1 plan contract.

Most of this module tested `parse_plan` and `parse_fix` -- the parser that refused a v1
planner's answer before it could reach an executor. Both went on 2026-09-20 with the planner
itself. What is here is what still has a caller, and each test exists because the rule behind
it was learned from a real failure rather than reasoned out.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_plan_schema -v
"""

from __future__ import annotations

import unittest

from setup_core.plan_schema import _check_predicate, looks_like_a_secret_value


def _check(raw, where='end_predicate'):
    problems: list = []
    out = _check_predicate(raw, where, problems)
    return out, problems


class SecretDetectorTest(unittest.TestCase):
    """A VALUE where only a NAME belongs. `store` refuses to record anything matching."""

    def test_credential_shaped_strings_are_caught(self):
        for token in (
            'sk-abcdefghijklmnopqrstuvwx',
            'ghp_abcdefghijklmnopqrstuvwxyz1234',
            'postgres://user:hunter2@db/app',
            'xoxb-1234567890-abcdefgh',
        ):
            self.assertTrue(looks_like_a_secret_value(token), token)

    def test_an_assignment_carrying_a_value_is_caught(self):
        self.assertTrue(looks_like_a_secret_value('PASSWORD=hunter2'))

    def test_a_variable_named_in_place_of_the_value_is_not_one(self):
        # Live 2026-12-18: a box sign-in `curl ... "password=$SETUP_TEST_PASSWORD"` refused
        # a verified setup's runbook.
        for ref in ('password=$SETUP_TEST_PASSWORD', 'password=${PW}',
                    '--data-urlencode "password=$SETUP_TEST_PASSWORD" http://localhost:8000/'):  # fmt: skip
            self.assertFalse(looks_like_a_secret_value(ref), ref)
        self.assertFalse(looks_like_a_secret_value('--data-urlencode "password=••••" http://x'))
        for value in ('password=$abc123xyz$', 'PASSWORD=$(cat f)', 'token=$X-real',
                      'password=••••abc'):  # fmt: skip
            self.assertTrue(looks_like_a_secret_value(value), value)

    def test_it_does_not_fire_on_ordinary_text(self):
        # A detector that fires on `npm` gets switched off, and then it detects nothing. The
        # tuning leans toward false positives, but not this far.
        for benign in (
            'npm',
            '--frozen-lockfile',
            'DATABASE_URL',
            'http://localhost:3000/',
            'docker compose up -d',
        ):
            self.assertFalse(looks_like_a_secret_value(benign), benign)

    def test_nothing_is_not_a_secret(self):
        for empty in (None, '', '   '):
            self.assertFalse(looks_like_a_secret_value(empty), repr(empty))


class EndCheckAdmissibilityTest(unittest.TestCase):
    """What `setup_agent` runs every agent-proposed end check through."""

    def test_http_ok_without_contains_is_refused(self):
        """THE Phase-0 false green.

        A Next.js app answered 200 at its root while every auth route 404'd and the server
        logged `MissingSecret` on every request. A status check would have recorded that as
        working and handed it to a teammate.
        """
        _out, problems = _check({'kind': 'http_ok', 'url': 'http://localhost:3000/'})
        self.assertTrue(any('error page' in p for p in problems))

    def test_http_ok_with_contains_is_accepted(self):
        out, problems = _check(
            {'kind': 'http_ok', 'url': 'http://localhost:3000/', 'contains': 'acme'}
        )
        self.assertEqual(problems, [])
        self.assertEqual(out.contains, 'acme')

    def test_exit_zero_cannot_be_an_end_predicate(self):
        _out, problems = _check({'kind': 'exit_zero'})
        self.assertTrue(any('cannot prove' in p for p in problems))

    def test_exit_zero_is_fine_anywhere_else(self):
        # It only lies when asked to stand for "the project works".
        _out, problems = _check({'kind': 'exit_zero'}, where='steps[0].predicate')
        self.assertEqual(problems, [])

    def test_an_unknown_kind_is_refused_by_name(self):
        _out, problems = _check({'kind': 'looks_fine_to_me'})
        self.assertTrue(any('unknown predicate kind' in p for p in problems))

    def test_each_kind_must_carry_what_it_needs(self):
        for raw, want in (
            ({'kind': 'port_listening'}, 'needs a port'),
            ({'kind': 'port_free'}, 'needs a port'),
            ({'kind': 'file_exists'}, 'needs a path'),
            ({'kind': 'cmd_exit_zero'}, 'needs an argv list'),
            ({'kind': 'cmd_exit_zero', 'argv': 'true'}, 'needs an argv list'),
        ):
            _out, problems = _check(raw)
            self.assertTrue(any(want in p for p in problems), raw)

    def test_a_predicate_that_is_not_an_object_is_refused(self):
        _out, problems = _check('http_ok')
        self.assertTrue(any('must be an object' in p for p in problems))

    def test_nothing_is_allowed_and_reads_as_nothing(self):
        out, problems = _check(None)
        self.assertIsNone(out)
        self.assertEqual(problems, [])

    def test_every_problem_is_reported_at_once(self):
        # A caller re-prompting a model should be able to say everything that was wrong.
        _out, problems = _check({'kind': 'http_ok'})
        self.assertGreaterEqual(len(problems), 2)


if __name__ == '__main__':
    unittest.main()
