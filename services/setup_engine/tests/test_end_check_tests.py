"""A project with no server proves itself by running its own tests -- and only its tests.

Real e2e, 2026-10-03: a Python library offered `python3 -m unittest` as its end check, as the
prompt told it to, and `parse_result` refused it because every `cmd_exit_zero` was refused.
The refusal exists because argv ["true"] once bought a verified green with no evidence; a TEST
RUN is evidence, so that one kind of command is accepted and nothing else is.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_end_check_tests -v
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from setup_core import flag
from setup_engine import agent as setup_agent
from setup_engine import cage as setup_cage
from setup_engine import container
from setup_engine.home_harness import isolate_home
from setup_engine.tests.cage_shim import exec_through_run


def _answer(check):
    body = json.dumps({'end_check': [check]})
    return f'# Runbook\n\nsteps\n\n```setup-result\n{body}\n```\n'


def _done(code=0, out=''):
    return subprocess.CompletedProcess([], code, stdout=out, stderr='')


class IsTestRunTest(unittest.TestCase):
    def test_test_runners_are_test_runs(self):
        for argv in (
            ['python3', '-m', 'unittest'],
            ['python', '-m', 'pytest', '-q'],
            ['/usr/local/bin/python3.12', '-m', 'unittest', 'discover'],
            ['pytest'],
            ['.venv/bin/pytest', 'tests'],
            ['uv', 'run', 'pytest'],
            ['poetry', 'run', 'pytest'],
            ['npm', 'test'],
            ['npm', 'run', 'test'],
            ['pnpm', 'test'],
            ['yarn', 'run', 'test'],
            ['npx', 'vitest', 'run'],
            ['npx', 'jest'],
            ['go', 'test', './...'],
            ['cargo', 'test'],
            ['make', 'test'],
            ['make', 'check'],
            ['mvn', 'test'],
            ['./gradlew', 'test'],
            ['gradle', 'test'],
            ['bundle', 'exec', 'rspec'],
            ['rspec'],
            ['mix', 'test'],
            ['dotnet', 'test'],
            ['vendor/bin/phpunit'],
            ['tox'],
            ['nox'],
            ['deno', 'test'],
            ['bun', 'test'],
            ['env', 'CI=1', 'npm', 'test'],
        ):
            self.assertTrue(setup_agent.is_test_run(argv), argv)

    def test_anything_else_is_not(self):
        for argv in (
            [],
            ['true'],
            ['python3', '-c', 'print(1)'],
            ['python3', '-m', 'http.server'],
            ['npm', 'run', 'build'],
            ['npm', 'install'],
            ['go', 'build'],
            ['make'],
            ['echo', 'pytest'],
            ['sh', '-c', 'pytest'],
            ['bash', '-lc', 'npm test'],
            ['python3', '-m', 'unittest', '||', 'true'],
            ['pytest', ';', 'true'],
            ['npm', 'test', '|', 'cat'],
            'pytest',
        ):
            self.assertFalse(setup_agent.is_test_run(argv), argv)


class TestRunEndCheckEndToEndTest(unittest.TestCase):
    """From the agent's raw answer, through `parse_result`, to Varic's verdict in the cage."""

    def setUp(self):
        isolate_home(self)
        self.checkout = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.checkout, True)
        patch = mock.patch.dict(os.environ, {flag.ENABLED_ENV: '1'})
        patch.start()
        self.addCleanup(patch.stop)
        self.machine = setup_cage.CageMachine(
            self.checkout,
            image='python:3.12',
            name='varic-setup-4-42',
            runtime=container.Runtime('docker'),
        )
        self.machine._started = True

    def _verdict(self, check, *answers):
        _, res, problems = setup_agent.parse_result(_answer(check))
        with (
            mock.patch.object(setup_cage.subprocess, 'run', side_effect=list(answers)) as run,
            exec_through_run(),
        ):
            passed, details = setup_agent._judge(
                res, problems, self.checkout, lambda e: None, self.machine, 0
            )
        return problems, passed, details, run

    def test_the_projects_unittest_run_is_accepted_and_verified(self):
        check = {'kind': 'cmd_exit_zero', 'argv': ['python3', '-m', 'unittest'], 'timeout_s': 300}
        problems, passed, details, run = self._verdict(check, _done(0, 'OK'))
        self.assertEqual(problems, [])
        self.assertTrue(passed, details)
        self.assertEqual(run.call_args.args[0][-3:], ['python3', '-m', 'unittest'])

    def test_npm_test_is_accepted(self):
        problems, passed, details, _ = self._verdict(
            {'kind': 'cmd_exit_zero', 'argv': ['npm', 'test']}, _done(0, 'passing')
        )
        self.assertEqual(problems, [])
        self.assertTrue(passed, details)

    def test_failing_tests_are_the_projects_miss(self):
        problems, passed, details, _ = self._verdict(
            {'kind': 'cmd_exit_zero', 'argv': ['python3', '-m', 'unittest']},
            _done(1, 'FAILED (failures=1)'),
        )
        self.assertEqual(problems, [])
        self.assertFalse(passed)
        self.assertIn('exited 1', details[0]['detail'])

    def _refused(self, check):
        problems, passed, details, run = self._verdict(check)
        self.assertFalse(passed)
        self.assertEqual(details, [])
        run.assert_not_called()
        self.assertTrue(problems)
        self.assertIn('pytest', problems[-1])
        return problems

    def test_true_is_refused_saying_what_is_accepted(self):
        problems = self._refused({'kind': 'cmd_exit_zero', 'argv': ['true']})
        self.assertIn('tests', problems[-1])

    def test_a_test_run_masked_by_or_true_is_refused(self):
        self._refused(
            {'kind': 'cmd_exit_zero', 'argv': ['python3', '-m', 'unittest', '||', 'true']}
        )
        self._refused(
            {'kind': 'cmd_exit_zero', 'argv': ['sh', '-c', 'python3 -m unittest || true']}
        )

    def test_exit_zero_is_refused(self):
        self._refused({'kind': 'exit_zero', 'argv': ['python3', '-m', 'unittest']})


if __name__ == '__main__':
    unittest.main()


class NoRunFlagsAreNotATestRun(unittest.TestCase):
    def test_listing_or_describing_runs_no_tests(self):
        for argv in (
            ['python3', '-m', 'pytest', '--collect-only'],
            ['pytest', '--co'],
            ['python3', '-m', 'unittest', '--help'],
            ['cargo', 'test', '--', '--list'],
            ['go', 'test', '-h'],
        ):
            self.assertFalse(setup_agent.is_test_run(argv), argv)

    def test_real_runs_still_pass(self):
        for argv in (['python3', '-m', 'pytest', '-q'], ['python3', '-m', 'unittest', 'discover']):
            self.assertTrue(setup_agent.is_test_run(argv), argv)

    def test_flags_that_list_or_skip_run_no_tests(self):
        for argv in (
            ['npx', 'jest', '--listTests'],
            ['pytest', '--setup-plan'],
            ['pytest', '--setup-only'],
            ['mvn', 'test', '-DskipTests'],
            ['mvn', 'test', '-DskipTests=true'],
            ['mvn', 'test', '-Dmaven.test.skip=true'],
            ['go', 'test', '-run', '^$', './...'],
            ['go', 'test', '-run', "'^$'", './...'],
            ['go', 'test', '-run=^$', './...'],
            ['go', 'test', '-test.run=^$'],
        ):
            self.assertFalse(setup_agent.is_test_run(argv), argv)

    def test_real_runs_with_flags_still_pass(self):
        for argv in (
            ['go', 'test', '-run', 'TestFoo', './...'],
            ['go', 'test', '-run=TestFoo'],
            ['pytest', '--setup-show'],
            ['mvn', 'test', '-Dtest=FooTest'],
            ['npx', 'jest', '--ci'],
        ):
            self.assertTrue(setup_agent.is_test_run(argv), argv)


class TestRunTimeoutTest(unittest.TestCase):
    """A test suite takes minutes, not the 10s every other predicate gets."""

    def test_a_test_run_with_no_timeout_gets_300s(self):
        _, res, problems = setup_agent.parse_result(
            _answer({'kind': 'cmd_exit_zero', 'argv': ['pytest']})
        )
        self.assertEqual(problems, [])
        self.assertEqual(res['end_check'][0]['timeout_s'], setup_agent.TEST_RUN_TIMEOUT_S)
        self.assertEqual(setup_agent.TEST_RUN_TIMEOUT_S, 300)

    def test_a_stated_timeout_is_kept(self):
        _, res, _ = setup_agent.parse_result(
            _answer({'kind': 'cmd_exit_zero', 'argv': ['npm', 'test'], 'timeout_s': 600})
        )
        self.assertEqual(res['end_check'][0]['timeout_s'], 600)

    def test_a_12s_suite_passes_natively(self):
        _, res, problems = setup_agent.parse_result(
            _answer({'kind': 'cmd_exit_zero', 'argv': ['go', 'test', './...']})
        )

        def suite(argv, timeout=None, **_kw):
            if timeout < 12:
                raise subprocess.TimeoutExpired(argv, timeout)
            return subprocess.CompletedProcess(argv, 0, stdout=b'ok', stderr=b'')

        with mock.patch('setup_core.predicates.subprocess.run', side_effect=suite):
            passed, details = setup_agent._judge(res, problems, '', lambda e: None, None, 0)
        self.assertTrue(passed, details)

    def test_other_predicates_keep_the_10s_default(self):
        from setup_core.model import Predicate

        self.assertEqual(
            Predicate.from_dict({'kind': 'cmd_exit_zero', 'argv': ['x']}).timeout_s, 10.0
        )
        self.assertEqual(
            Predicate.from_dict({'kind': 'http_ok', 'url': 'http://x/'}).timeout_s, 10.0
        )
