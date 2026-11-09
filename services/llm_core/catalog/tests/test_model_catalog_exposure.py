"""Slice 3 (QM_SLICE_3_CATALOG.md): a vendor is exposed in ALL its seams or none.

Exposure has THREE gates and they can disagree silently — a model may be
selectable in the picker, runnable by some runtime, and connectable with a
credential the product can actually hold, and nothing forces those three to move
together. Half-exposed is dangerous in either direction: selectable-but-not-runnable
strands a harness at claim time, runnable-but-not-selectable is a vendor nobody
can pick, and selectable-but-not-connectable refuses every run with
NoProjectCredential. This module is the one that asserts they move together, which
is why it is its own sibling rather than a section of the resolution tests.

No network, no Django. Run: python3 -m unittest llm_core.catalog.tests.test_model_catalog_exposure
"""

import os
import re
import unittest

HERE = os.path.abspath(__file__)

from llm_core.catalog import model_catalog_gen as gen


class ExposedVendorIsCoherentTest(unittest.TestCase):
    """A vendor is exposed in ALL its seams or none of them.

    This replaces UnexposedVendorTest, which pinned the opposite state while the
    live corpus was red. The lesson it encoded survives and is the reason this
    test exists at all: `RUNNABLE_RUNTIMES` guards explicit model SELECTION and
    never tier RESOLUTION, so the two can disagree silently. Half-exposed is the
    dangerous state in either direction — selectable-but-not-runnable strands a
    project's harness at claim time, runnable-but-not-selectable is a vendor
    nobody can pick. Assert they move together.
    """

    GOOGLE_IDS = ('gemini-3.1-pro-preview', 'gemini-3.6-flash', 'gemini-3.5-flash-lite')

    def test_every_selectable_provider_resolves_at_every_tier(self):
        for provider in gen.providers():
            for tier in ('cheap', 'mid', 'best'):
                self.assertIsNotNone(
                    gen.model_for_tier(tier, provider), f'{provider} has no {tier}-tier model'
                )

    def test_every_selectable_model_runs_on_a_runnable_runtime(self):
        """The seam that would strand a harness after the job was claimed."""
        services = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
        path = os.path.join(services, 'backend', 'devtools', 'api', 'harnesses.py')
        runnable = None
        with open(path) as f:
            for line in f:
                if line.startswith('RUNNABLE_RUNTIMES'):
                    runnable = set(re.findall(r"'([a-z]+)'", line))
                    break
        self.assertIsNotNone(runnable, 'could not read RUNNABLE_RUNTIMES')
        for m in gen.SELECTABLE:
            self.assertIn(
                m['dialect'],
                runnable,
                f'{m["id"]} is selectable but {m["dialect"]} is not runnable',
            )

    def test_the_google_rows_route_to_pi(self):
        for mid in self.GOOGLE_IDS:
            self.assertEqual(gen.dialect_for(mid), 'pi')
            self.assertEqual(gen.provider_for(mid), 'google')


if __name__ == '__main__':
    unittest.main()
