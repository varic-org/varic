"""Which model setup runs on: the provider's middle tier, and its best one after two messages
that did not end verified (2026-10-08: the cheap model could not set up a Django + Next.js repo).

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_setup_model -v
"""

from __future__ import annotations

import types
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

    def test_the_stronger_model_is_the_same_providers_best(self):
        model = llm.setup_model(providers=['openai'])
        best = llm.stronger_model(model)
        self.assertEqual(best, catalog.model_for_tier('best', catalog.provider_for(model)))
        self.assertEqual(catalog.provider_for(best), catalog.provider_for(model))
        # Already on it: nowhere further to go.
        self.assertEqual(llm.stronger_model(best), '')


class StepUpTest(unittest.TestCase):
    def conv(self, misses, stronger='zz-best'):
        moved = []
        session = types.SimpleNamespace(set_model=moved.append)
        conv = types.SimpleNamespace(
            model='zz-mid', _stronger=stronger, misses=misses, session=session
        )
        return conv, moved

    def test_one_miss_keeps_the_model(self):
        conv, moved = self.conv(1)
        Conversation.step_up(conv)
        self.assertEqual((conv.model, moved), ('zz-mid', []))

    def test_two_misses_move_the_rest_of_the_conversation_up_once(self):
        conv, moved = self.conv(llm.STEP_UP_AFTER)
        Conversation.step_up(conv)
        Conversation.step_up(conv)
        self.assertEqual((conv.model, moved), ('zz-best', ['zz-best']))

    def test_a_model_the_caller_named_is_never_changed(self):
        conv, moved = self.conv(5, stronger='')
        Conversation.step_up(conv)
        self.assertEqual((conv.model, moved), ('zz-mid', []))

    def test_a_switch_that_fails_leaves_it_on_the_model_it_has(self):
        conv, _ = self.conv(3)

        def refuse(model):
            raise RuntimeError('no')

        conv.session.set_model = refuse
        with self.assertLogs('setup_engine.conversation', 'WARNING'):
            Conversation.step_up(conv)
        self.assertEqual((conv.model, conv._stronger), ('zz-mid', ''))


if __name__ == '__main__':
    unittest.main()
