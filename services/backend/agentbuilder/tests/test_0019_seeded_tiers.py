"""Migration 0019 on rows the real seeder wrote: forward names tiers, reverse puts the Claude
ids back, and a default a person edited is left as they left it, both ways. A step an older
app wrote with a Claude id after 0019 ran is brought to the tier on the next read.

Run: infra/scripts/backend_tests.sh agentbuilder.tests.test_0019_seeded_tiers
"""

import copy
import importlib

from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.test import TestCase, tag

from devtools.models import Project

from ..default_workflows import ensure_default_workflows
from ..models import WorkflowDefinition

migration = importlib.import_module('agentbuilder.migrations.0019_seeded_steps_name_tiers')
_LATER = importlib.import_module('agentbuilder.migrations.0029_step_models_2026_12').SUCCESSOR


def _models(d):
    return {
        n['id']: n['config']['cfg'].get('model') for n in d.nodes or [] if n.get('type') == 'agent'
    }


@tag('desktop')
class SeededTiersMigrationTest(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user('tiers', 'tiers@test.com', 'pw')
        self.project = Project.objects.create(owner=user, name='P', github_repo='o/r')
        ensure_default_workflows(self.project, include_deprecated=True)
        self.rows = list(WorkflowDefinition.objects.filter(project=self.project, kind='default'))
        self.seeded = {d.pk: copy.deepcopy(d.nodes) for d in self.rows}
        # The 'sonnet'/'tier:mid' steps live on the deprecated Slack seed; edit a different row.
        self.edited = next(d for d in self.rows if d.seed_key == 'debug_report')
        self.edited.customized = True
        self.edited.save(update_fields=['customized'])

    def _fresh(self):
        return {d.pk: d for d in WorkflowDefinition.objects.filter(project=self.project)}

    def test_the_seeder_writes_tiers_and_no_claude_id(self):
        said = {m for d in self.rows for m in _models(d).values()}
        self.assertTrue(said & {'tier:mid', 'tier:best'}, said)
        self.assertFalse(said & set(migration._TIERS), said)

    def test_reverse_then_forward_round_trips_and_leaves_an_edited_row_alone(self):
        migration.backwards(django_apps, None)
        back = self._fresh()
        untouched = [d for pk, d in back.items() if pk != self.edited.pk]
        said = {m for d in untouched for m in _models(d).values()}
        self.assertTrue(said <= {'sonnet', 'claude-opus-4-8', None, ''}, said)
        self.assertIn('sonnet', said)
        self.assertEqual(back[self.edited.pk].nodes, self.seeded[self.edited.pk])

        migration.forwards(django_apps, None)
        for pk, d in self._fresh().items():
            self.assertEqual(d.nodes, self.seeded[pk])

    def test_every_claude_id_a_seed_wrote_maps_to_its_tier(self):
        row = next(d for d in self.rows if d.pk != self.edited.pk and _models(d))
        for old, tier in migration._TIERS.items():
            for node in row.nodes:
                if node.get('type') == 'agent':
                    node['config']['cfg']['model'] = old
            row.save(update_fields=['nodes'])
            migration.forwards(django_apps, None)
            self.assertEqual(set(_models(self._fresh()[row.pk]).values()), {tier}, old)

    def test_a_person_s_own_model_choice_in_an_edited_row_survives_forward_spelled_in_full(self):
        node = next(n for n in self.edited.nodes if n.get('type') == 'agent')
        for alias, full in [
            ('sonnet', 'claude-sonnet-4-6'),
            ('haiku', 'claude-haiku-4-5-20251001'),
            ('claude-haiku-4-5', 'claude-haiku-4-5-20251001'),
            ('gpt-5.6-terra', 'gpt-5.6-terra'),
        ]:
            node['config']['cfg']['model'] = alias
            self.edited.save(update_fields=['nodes'])
            migration.forwards(django_apps, None)
            self.assertIn(full, _models(self._fresh()[self.edited.pk]).values(), alias)

    def test_every_alias_a_step_can_hold_is_a_catalog_id(self):
        from llm_core.catalog import model_catalog_gen as catalog

        for alias, full in migration._FULL.items():
            # 0029 moves 0019's frozen targets to the 2026-12 catalog.
            self.assertTrue(catalog.provider_for(_LATER.get(full, full)), full)
            self.assertNotEqual(catalog.provider_for(alias), 'anthropic', alias)
        self.assertLessEqual(set(catalog.aliases()), set(migration._FULL))

    def test_every_id_a_seed_wrote_lands_on_a_catalog_id_in_an_edited_row(self):
        from llm_core.catalog import model_catalog_gen as catalog

        from ..seed_legacy import RETIRED_SEED_MODELS

        self.assertEqual(migration._TIERS, RETIRED_SEED_MODELS)
        for old in RETIRED_SEED_MODELS:
            full = migration._FULL.get(old, old)
            self.assertTrue(catalog.provider_for(_LATER.get(full, full)), old)

    def test_a_claude_id_written_after_0019_is_brought_to_the_tier_on_read(self):
        row = next(
            d for d in self.rows if d.pk != self.edited.pk and 'tier:mid' in _models(d).values()
        )
        for node in row.nodes:
            if node.get('type') == 'agent' and node['config']['cfg'].get('model') == 'tier:mid':
                node['config']['cfg']['model'] = 'sonnet'
        row.save(update_fields=['nodes'])
        ensure_default_workflows(self.project, include_deprecated=True)
        self.assertEqual(self._fresh()[row.pk].nodes, self.seeded[row.pk])
