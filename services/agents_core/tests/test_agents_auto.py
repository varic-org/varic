import threading
import time
import unittest

from agents_core import gate


class AutoApproveTests(unittest.TestCase):
    def gate(self, sure):
        g = gate.Gate([{'pattern': 'shell', 'action': 'ask'}], None)
        self.addCleanup(g.close)
        self.asked, self.steps = [], []
        g.step = lambda kind, name, payload: self.steps.append((kind, payload))

        def auto(tool, text):
            self.asked.append(text)
            if isinstance(sure, Exception):
                raise sure
            return sure

        g.auto = auto
        g.secrets.append('hunter2')
        return g

    def ask(self, g, command):
        out = []
        threading.Thread(target=lambda: out.append(g.ask({'tool': 'bash', 'input': {'command': command}})),
                         daemon=True).start()  # fmt: skip
        while not out and not any(k == 'approval' for k, _ in self.steps):
            time.sleep(0.01)
        return out[0] if out else None

    def test_a_sure_decision_model_runs_it_and_says_so(self):
        g = self.gate(0.93)
        self.assertEqual(self.ask(g, 'npm test --token hunter2'), {'decision': 'allow'})
        self.assertEqual(self.asked, ['npm test --token [redacted]'])
        self.assertIn('Allowed by the decision model (0.93)', self.steps[0][1]['message'])

    def test_an_unsure_or_silent_model_leaves_it_to_the_person(self):
        for sure, said in (
            (0.42, 'not sure (0.42)'),
            (ValueError('no key'), 'did not answer (no key)'),
        ):
            g = self.gate(sure)
            self.assertIsNone(self.ask(g, 'make deploy'))
            approval = next(p for k, p in self.steps if k == 'approval')
            self.assertIn(said, approval['why'])

    def test_what_always_asks_never_reaches_the_model(self):
        g = self.gate(0.99)
        self.assertIsNone(self.ask(g, 'git push --force origin main'))
        self.assertEqual(self.asked, [])

    def test_allow_all_runs_what_would_ask_and_a_block_still_blocks(self):
        g = gate.Gate(
            [{'pattern': 'rm -rf *', 'action': 'block'}, {'pattern': 'shell', 'action': 'ask'}],
            None,
        )
        self.addCleanup(g.close)
        steps = []
        g.step = lambda kind, name, payload: steps.append(payload)
        g.allow_all = True
        self.assertEqual(g.ask({'tool': 'bash', 'input': {'command': 'git push --force origin main'}}),
                         {'decision': 'allow'})  # fmt: skip
        self.assertIn('allow all', steps[0]['message'])
        self.assertEqual(
            g.ask({'tool': 'bash', 'input': {'command': 'rm -rf build'}})['decision'], 'deny'
        )
