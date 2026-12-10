"""A message typed while a command runs is answered at once from the run's state, and still
reaches the agent with the reply beside it."""

from __future__ import annotations

import threading
import time
import unittest
from types import SimpleNamespace

from setup_core.redact import Redactor
from setup_engine import quick_reply as qr
from setup_engine.sequence import Sequence


class _Inbox:
    def __init__(self):
        self.told = []

    def pending(self):
        return [{'question': 'Run `npm ci`?'}]

    def tell(self, text):
        self.told.append(text)


class _Shell:
    def __init__(self, running=True):
        self.current = ('docker compose build django', time.monotonic() - 125) if running else None
        self.log = [
            {'argv': ['git', 'status'], 'exit_code': 0},
            {'argv': ['npm', 'run', 'dev'], 'background': True, 'pid': 7},
        ]
        self.budget = None
        self.began = time.monotonic() - 600

    def recorded(self):
        return [{**e, 'ended': False} if e.get('background') else e for e in self.log]

    def _step_id(self, argv):
        return ' '.join(argv)[:80]


def _conv(running=True, keys=None, model='openrouter/moonshotai/kimi-k2'):
    return SimpleNamespace(
        shell=_Shell(running),
        installing='',
        state='working',
        branch={'name': 'main', 'commit': 'abc1234def', 'default': 'master'},
        model=model,
        machine=None,
        inbox=_Inbox(),
        compose_apps=[SimpleNamespace(service='django')],
        cancel=threading.Event(),
        redactor=Redactor(),
        provider_keys=dict(keys if keys is not None else {'openrouter': 'k-1'}),
        base_urls={},
        endpoint={},
    )


class FactsTest(unittest.TestCase):
    def test_says_branch_command_services_and_asks(self):
        text = qr.facts(_conv())
        self.assertIn('`main` @abc1234', text)
        self.assertIn('default is `master`', text)
        self.assertIn('Running now: `docker compose build django` for 2m', text)
        self.assertIn('`npm run dev` -> running in the background', text)
        self.assertIn('`git status` -> exit 0', text)
        self.assertIn('Run `npm ci`?', text)
        self.assertIn('docker compose: django', text)


class AnswerTest(unittest.TestCase):
    def test_one_call_on_the_runs_model_with_its_key(self):
        seen = {}

        def complete(provider, model, key, prompt, **kw):
            seen.update(provider=provider, model=model, key=key, prompt=prompt, **kw)
            return SimpleNamespace(text=' On `main`. ')

        said = qr.answer(_conv(), 'which branch?', complete=complete)
        self.assertEqual(said, 'On `main`.')
        self.assertEqual((seen['provider'], seen['key']), ('openrouter', 'k-1'))
        self.assertIn('The person wrote: which branch?', seen['prompt'])
        self.assertIn('Run state:', seen['prompt'])

    def test_no_key_no_reply(self):
        called = []
        said = qr.answer(_conv(keys={}), 'hi', complete=lambda *a, **k: called.append(1))
        self.assertEqual((said, called), ('', []))

    def test_a_failed_call_is_no_reply(self):
        def boom(*a, **k):
            raise RuntimeError('down')

        self.assertEqual(qr.answer(_conv(), 'hi', complete=boom), '')

    def test_the_prompt_is_masked(self):
        conv = _conv()
        conv.redactor.add('s3cr3t-value', sure=True)
        conv.shell.log.append({'argv': ['echo', 's3cr3t-value'], 'exit_code': 0})
        seen = {}
        qr.answer(conv, 'x', complete=lambda *a, **k: seen.setdefault('p', a[3]) and None)
        self.assertNotIn('s3cr3t-value', seen['p'])


class HeardTest(unittest.TestCase):
    def _run(self, conv, text='which branch?'):
        out = []
        q = qr.QuickReply(conv, out.append)
        orig = qr.answer
        qr.answer = lambda c, t: 'On `main`.'
        try:
            started = q.heard(text)
            for _ in range(100):
                if q._busy.acquire(blocking=False):
                    q._busy.release()
                    break
                time.sleep(0.01)
        finally:
            qr.answer = orig
        return started, out

    def test_reply_goes_out_and_the_agent_is_told(self):
        conv = _conv()
        started, out = self._run(conv)
        self.assertTrue(started)
        self.assertEqual(out, [{'event': 'said', 'text': 'On `main`.', 'quick': True}])
        self.assertIn('already answered', conv.inbox.told[0])
        self.assertIn('On `main`.', conv.inbox.told[0])

    def test_not_while_no_command_runs(self):
        started, out = self._run(_conv(running=False))
        self.assertEqual((started, out), (False, []))

    def test_not_after_stop(self):
        conv = _conv()
        conv.cancel.set()
        self.assertEqual(self._run(conv), (False, []))


class AsideTest(unittest.TestCase):
    def test_aside_does_not_let_held_steps_go(self):
        out = []
        seq = Sequence(out.append)
        seq.tool('t1')
        seq.emit({'event': 'step_started', 'id': 'build'})
        seq.aside({'event': 'said', 'text': 'quick'})
        self.assertEqual(out, [{'event': 'said', 'text': 'quick'}])
        seq.round(['t1'], [{'event': 'said', 'text': 'Building:'}])
        self.assertEqual([e['event'] for e in out], ['said', 'said', 'step_started'])


if __name__ == '__main__':
    unittest.main()
