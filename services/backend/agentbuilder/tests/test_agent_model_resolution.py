"""The workflow agent node's model value — backward compatibility, and honesty.

**Backward compatibility.** Workflows saved before the builder adopted the shared model
picker stored a tier ALIAS in `cfg.model` ('opus' | 'sonnet' | 'haiku' | 'fable'). They must
resolve to exactly the model they resolved to before.

**Honesty.** A step's model is never swapped for another: an id is kept as chosen and the
election (`utility_llm.route`) runs it on its own vendor or refuses by name. A step naming
nothing runs the project default — and a project that selected nothing has no model at all,
never a Claude stand-in.

Hermetic: no DB, no key, no network.
Run: infra/scripts/backend_tests.sh agentbuilder.tests.test_agent_model_resolution
"""

import unittest

from ..run_builder import _resolve_agent_model


class AgentModelResolutionTests(unittest.TestCase):
    def test_legacy_aliases_resolve_to_the_same_ids_as_before(self):
        # The only three values the old 3-item builder Select could ever write.
        for alias, expected in {
            'opus': 'claude-opus-5-5',
            'sonnet': 'claude-sonnet-5-5',
            'haiku': 'claude-haiku-5-5',
        }.items():
            with self.subTest(alias=alias):
                self.assertEqual(_resolve_agent_model(alias), expected)

    def test_fable_no_longer_silently_downgrades(self):
        # The builder has offered Fable since it shipped; the hand-written map never
        # learned it, so `.get(value, haiku)` quietly ran every Fable workflow on Haiku.
        self.assertEqual(_resolve_agent_model('fable'), 'claude-fable-5-2')

    def test_a_real_catalog_id_passes_through(self):
        self.assertEqual(_resolve_agent_model('claude-opus-5-5'), 'claude-opus-5-5')

    def test_a_step_naming_nothing_on_a_project_with_nothing_has_no_model(self):
        for value in ['', None, '   ', 'tier:best']:
            with self.subTest(value=value):
                self.assertEqual(_resolve_agent_model(value), '')

    def test_an_id_is_never_swapped_for_another(self):
        for value in ('some-byo-model', 'gpt-6.2-sol', 'endpoint/qwen3:8b'):
            with self.subTest(value=value):
                self.assertEqual(_resolve_agent_model(value), value)
