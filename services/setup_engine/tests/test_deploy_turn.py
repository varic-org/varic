"""Production evidence, the branch, and the stop report a person can act on (R744, R745).

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_deploy_turn -v
"""

from __future__ import annotations

import json
import os
import time
import types
import unittest

from setup_core import runtimes_deploy
from setup_engine import deploy_turn, runtime_prep, verdict
from setup_engine.tests.test_conversation import _Harness

STALE = {'name': 'main', 'commit': 'abc1234' + '0' * 33, 'date': time.time() - 700 * 86400,
         'default': 'master', 'default_commit': 'f' * 40, 'default_date': time.time() - 60}  # fmt: skip
DOCKERFILE = (
    'FROM --platform=linux/amd64 python:3.11-slim-trixie\n'
    'RUN apt-get update && apt-get install -y libpq-dev libsndfile1\n'
)


def result(**res) -> str:
    return f'# Run it\n\nNothing ran.\n\n```setup-result\n{json.dumps(res)}\n```'


class ComposeAppInARunTest(_Harness, unittest.TestCase):
    """The repository runs its code in a compose service: the first prompt says to run it there."""

    def test_the_first_prompt_names_the_service_that_runs_the_code(self):
        with open(os.path.join(self.repo, 'docker-compose.yml'), 'w') as fh:
            fh.write('services:\n  web:\n    build: .\n    volumes:\n      - .:/app\n')
        prompts = []

        def script(s, prompt):
            prompts.append(prompt)
            return result(blocked_by='stop here', invented=[])

        self._start(self._conv(script))
        self._wait('done')
        self.assertIn('service `web` builds from this repository, mounts it at `/app`', prompts[0])
        self.assertIn('`docker compose up -d web`', prompts[0])
        self.assertIn('## Test login', prompts[0])
        self.assertIn('`docker compose exec web ...`', prompts[0])


class StopReportInARunTest(_Harness, unittest.TestCase):
    def setUp(self):
        super().setUp()
        for rel, text in {'Dockerfile': DOCKERFILE, 'runtime.txt': 'python-3.9.5\n',
                          'docker-compose.yml': 'services: {}\n'}.items():  # fmt: skip
            with open(os.path.join(self.repo, rel), 'w') as fh:
                fh.write(text)

    def test_the_agents_stop_carries_production_and_what_is_different_here(self):
        prompts = []

        def script(s, prompt):
            prompts.append(prompt)
            return result(
                blocked_by='Install libsndfile, or tell me how you run it.',
                failed='`pip install -r requirements.txt`: OSError: sndfile library not found',
                cause="soundfile needs libsndfile, which production's Dockerfile installs",
                question='How do you run this locally?',
                options=['docker compose up', 'By hand: tell me the steps'],
                invented=[],
            )

        conv = self._conv(script, branch=STALE)
        self._start(conv)
        out = self._wait('done')['outcome']
        first = prompts[0]
        self.assertIn('## How production runs this', first)
        self.assertIn('`python:3.11-slim-trixie` -> Python 3.11', first)
        self.assertIn('libpq-dev, libsndfile1', first)
        self.assertIn('## Branch\nSetting up `main` @abc1234', first)
        said = [e['text'] for e in self.events if e['event'] == 'said']
        self.assertTrue(said and said[0].startswith('Setting up `main` @abc1234'), said)
        r = out['stop_report']
        self.assertEqual(r['kind'], 'blocked')
        self.assertIn('sndfile library not found', r['failed'])
        self.assertIn('libsndfile', r['cause'])
        self.assertIn('python:3.11-slim-trixie', r['production'])
        self.assertTrue(r['differs'][0].startswith('setting up `main`'))
        self.assertTrue(any('libsndfile1' in d for d in r['differs']))
        self.assertEqual(r['question'], 'How do you run this locally?')
        self.assertEqual(r['you_do'], 'How do you run this locally? (a) docker compose up '
                                      '(b) By hand: tell me the steps')  # fmt: skip
        self.assertTrue(out['blocked_by'])

    def test_an_unforced_stop_is_still_challenged_once_and_gets_varics_question(self):
        prompts = []

        def script(s, prompt):
            prompts.append(prompt)
            return result(blocked_by='It does not work here.', invented=[])

        conv = self._conv(script)
        self._start(conv)
        out = self._wait('done')['outcome']
        self.assertEqual(prompts[1], verdict.CHALLENGE, 'the challenge was skipped')
        r = out['stop_report']
        self.assertEqual(r['cause'], 'It does not work here.')
        self.assertEqual(r['options'][0], '`docker compose up`')
        self.assertEqual(r['question'], deploy_turn.ASK)

    def test_leave_it_is_a_no_the_run_ends_blocked_on_their_choice_without_a_challenge(self):
        prompts = []

        def script(s, prompt):
            prompts.append(prompt)
            s.shell.call('ask_user', {'question': 'pandas 1.2.3 does not build here. Change it?',
                                      'options': ['Create a ticket to fix it', 'Leave it'],
                                      'recommended': 'Create a ticket to fix it'})  # fmt: skip
            return result(blocked_by='pandas 1.2.3 needs a code change; they chose to leave it.',
                          invented=[])  # fmt: skip

        conv = self._conv(script)
        self._start(conv)
        ask = self._wait('needs_you')['ask']
        self.assertEqual(ask['declines'], ['Leave it'])
        conv.answer(ask['id'], 'Leave it')
        out = self._wait('done')['outcome']
        self.assertEqual(len(prompts), 1, f'challenged after "Leave it": {prompts[1:]}')
        self.assertIn('leave it', out['blocked_by'])
        self.assertFalse(out['verified'])


def fake(**kw):
    return types.SimpleNamespace(**{'deploy': None, 'here': {}, 'branch': {}, **kw})


class ReportShapeTest(unittest.TestCase):
    def test_a_stale_branch_leads_the_options(self):
        r = deploy_turn.report(fake(branch=STALE), failed='x', cause='y')
        self.assertEqual(r['options'][0], 'Set up `master` instead: it is the default branch')
        self.assertEqual(r['options'][-1], "It needs a value I don't have: which?")
        self.assertEqual(set(r), {'kind', 'why', 'failed', 'cause', 'production', 'differs',
                                  'question', 'options', 'tried', 'you_do'})  # fmt: skip

    def test_text_is_clipped(self):
        r = deploy_turn.report(fake(), failed='x' * 1000, cause='c', question='q?', opts=['o'] * 9)
        self.assertLessEqual(len(r['failed']), 403)
        self.assertEqual(len(r['options']), 4)

    def test_a_limit_report_keeps_varics_words_and_gains_the_rest(self):
        ev = runtimes_deploy.Evidence(packages=[('libsndfile1', 'Aptfile', 'default')],
                                      files=['Aptfile'])  # fmt: skip
        limit = {'why': 'Setup stopped: one step failed 3 times.', 'failed': '`pip install`: boom',
                 'tried': ['a', 'b'], 'you_do': 'Read what failed above, fix it, and send a '
                 'message to try again.', 'step': 'pip install', 'tries': 3, 'minutes': 4}  # fmt: skip
        got = deploy_turn.enrich(fake(deploy=ev, here={'os': 'Linux'}), limit)
        for k in ('why', 'failed', 'tried', 'step', 'tries', 'minutes'):
            self.assertEqual(got[k], limit[k])
        self.assertEqual(got['kind'], 'limit')
        self.assertIn('libsndfile1', got['differs'][0])
        self.assertTrue(got['you_do'].startswith(deploy_turn.ASK))
        named = {**limit, 'you_do': 'Free disk space.'}
        self.assertEqual(deploy_turn.enrich(fake(), named)['you_do'], 'Free disk space.')

    def test_limited(self):
        self.assertTrue(deploy_turn.limited({'stop_report': {'why': 'x'}}))
        self.assertTrue(deploy_turn.limited({'stop_report': {'kind': 'limit'}}))
        self.assertFalse(deploy_turn.limited({'stop_report': {'kind': 'blocked'}}))
        self.assertFalse(deploy_turn.limited({'stop_report': None}))
        self.assertFalse(deploy_turn.limited(None))

    def test_partial_tail(self):
        self.assertEqual(deploy_turn.partial_tail(fake()), '')
        tail = deploy_turn.partial_tail(fake(branch=STALE))
        self.assertTrue(tail.startswith(' Different from production here: setting up `main`'))


class PrepareFollowsProductionTest(unittest.TestCase):
    def test_a_stale_runtime_txt_gives_way_to_the_production_dockerfile(self):
        from setup_core.tests.test_runtimes_deploy import tree

        root = tree({'runtime.txt': 'python-3.9.5\n', 'Dockerfile': 'FROM python:3.11-slim\n'})
        got = runtime_prep.prepare(root, installer=None)
        self.assertIn('`Dockerfile` asks for 3.11', got.facts)
        self.assertIn('`runtime.txt` says 3.9.5, the production `Dockerfile` uses', got.facts)


if __name__ == '__main__':
    unittest.main()
