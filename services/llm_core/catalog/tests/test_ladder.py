"""One rule picks the model for real work on every provider: the middle tier, then the same
provider's best -- never the cheap tier and never another vendor's model.

Run: PYTHONPATH=services python -m unittest llm_core.catalog.tests.test_ladder -v
"""

from __future__ import annotations

import unittest

from llm_core.catalog import ladder
from llm_core.catalog import model_catalog_gen as catalog


class LadderTest(unittest.TestCase):
    def test_every_provider_starts_on_its_middle_tier_and_steps_up_to_its_own_best(self):
        for provider in catalog.providers():
            with self.subTest(provider=provider):
                start, stronger = ladder.ladder('setup', [provider])
                self.assertEqual(catalog.provider_for(start), provider)
                self.assertEqual(start, catalog.model_for_tier('mid', provider))
                self.assertNotEqual(start, catalog.auxiliary_model(provider))
                if stronger:
                    self.assertEqual(catalog.provider_for(stronger), provider)
                    self.assertEqual(stronger, catalog.model_for_tier('best', provider))

    def test_the_best_model_has_nowhere_further_to_go(self):
        for provider in catalog.providers():
            best = catalog.model_for_tier('best', provider)
            self.assertEqual(ladder.stronger(best), '')

    def test_a_projects_own_endpoint_model_is_never_swapped_for_a_vendors(self):
        self.assertEqual(ladder.stronger('endpoint/qwen3:8b'), '')

    def test_a_model_nobody_knows_gets_no_step_up(self):
        self.assertEqual(ladder.stronger('zz-not-a-model'), '')
        self.assertEqual(ladder.stronger(''), '')


if __name__ == '__main__':
    unittest.main()
