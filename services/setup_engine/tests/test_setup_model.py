"""Which model setup runs on: the provider's middle tier (2026-10-08: the cheap model could not
set up a Django + Next.js repo), and exactly that model to the end -- no step up (R732).

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_setup_model -v
"""

from __future__ import annotations

import unittest

from llm_core.catalog import model_catalog_gen as catalog
from setup_engine import llm
from setup_engine.conversation import Conversation


class SetupModelTest(unittest.TestCase):
    def test_setup_starts_on_the_middle_tier_not_the_cheap_one(self):
        for provider in ('anthropic', 'openai'):
            model = llm.setup_model(providers=[provider])
            self.assertEqual(model, catalog.model_for_tier('mid', provider))
            self.assertNotEqual(model, catalog.model_for('classifier', [provider]))

    def test_nothing_connected_is_no_model_not_claude(self):
        self.assertEqual(llm.setup_model(), '')
        self.assertEqual(llm.setup_model(providers=['endpoint']), '')

    def test_a_conversation_with_no_model_refuses_by_name(self):
        with self.assertRaises(llm.PlannerUnavailable) as caught:
            Conversation('/tmp', project=None)
        self.assertIn('No AI chosen for this project', str(caught.exception))

    def test_setup_runs_the_model_it_was_handed_and_never_steps_up(self):
        conv = Conversation('/tmp', project=None, model='zz-mid')
        self.assertEqual(conv.model, 'zz-mid')
        for gone in ('step_up', 'misses', '_stronger'):
            self.assertFalse(hasattr(conv, gone), gone)
        self.assertFalse(hasattr(llm, 'stronger_model'))
        self.assertFalse(hasattr(llm, 'STEP_UP_AFTER'))


if __name__ == '__main__':
    unittest.main()
