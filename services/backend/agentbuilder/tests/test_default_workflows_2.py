"""The unedited-row upgrade of seeded agent steps (OWNED_MCP_CLIENT_PLAN D3 / DEBUG_LANE
§16.10) — split from `test_default_workflows.py` at the 500-line wall. Everything about
materializing a default is still there; everything about bringing an EXISTING row up to the
current seed is here.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_default_workflows_2
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from .. import default_workflows
from ..default_workflows import (
    _LENSES,
    DEBUG_LANE_KEY,
    DEFAULT_WORKFLOWS,
    PR_REVIEW_KEY,
    _nodes_for_seed,
    ensure_default_workflows,
)
from ..fixtures import project_for
from ..models import WorkflowDefinition
from ..seed_legacy import LEGACY_AGENT_CFGS


def _without_switch(node):
    """`node` as the PRE-PR seed materialized it where its prose did not change: the switch
    never written. Nodes whose prose DID change are rebuilt from `seed_legacy` instead."""
    cfg = {k: v for k, v in (node['config'].get('cfg') or {}).items() if k != 'use_project_sources'}
    return {**node, 'config': {**node['config'], 'cfg': cfg}}


def _cfg(d, node_id):
    return next(n for n in d.nodes if n['id'] == node_id)['config']['cfg']


def _seeded(project, seed_key):
    tpl = next(t for t in DEFAULT_WORKFLOWS if t['seed_key'] == seed_key)
    return {n['id']: n for n in _nodes_for_seed(tpl['nodes'], project)}


class UneditedSeededStepsAreUpgradedTests(TestCase):
    """OWNED_MCP_CLIENT_PLAN D3's rider (DEBUG_LANE §16.10): a row materialized before the
    seeds shipped the switch is brought up to the current seed IN PLACE, per node, where
    that node is byte-equal to something a seed SHIPPED — and a node a human touched is
    left exactly alone. Cloud is get-or-create, so without this every existing project
    would keep the old seed forever.

    THE OLD ROWS ARE BUILT FROM THE PINNED LEGACY LITERALS, never from the current seed:
    the first cut of these tests stripped the switch off the current seed and passed while
    the upgrade reached zero real `respond` rows, because the same PR had rewritten that
    brief. A test that manufactures the old row from the new seed cannot see that.
    """

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')
        ensure_default_workflows(self.project)

    def _old_row(self, seed_key, legacy=None, customized=False):
        """The row as an OLD seed materialized it: every agent node switch-less, and the
        nodes named in `legacy` ({node_id: variant cfg}) holding that pinned variant,
        materialized (model + skills) exactly as the seed of the day did it."""
        d = WorkflowDefinition.objects.get(project=self.project, seed_key=seed_key)
        variants = {
            n['id']: n['config']['cfg']
            for n in _nodes_for_seed(
                [
                    {'id': nid, 'type': 'agent', 'config': {'cfg': dict(cfg)}}
                    for nid, cfg in (legacy or {}).items()
                ],
                self.project,
            )
        }
        nodes = []
        for n in d.nodes:
            n = _without_switch(n)
            if n['id'] in variants:
                n = {**n, 'config': {**n['config'], 'cfg': variants[n['id']]}}
            nodes.append(n)
        d.nodes, d.customized = nodes, customized
        d.save(update_fields=['nodes', 'customized'])
        return d

    def test_every_pinned_legacy_variant_is_recognised_and_brought_to_the_current_seed(self):
        """One case per (seed, node, shipped variant) — the whole of `seed_legacy`, so a
        variant added later is covered by being listed. The node is brought up WHOLE:
        switch, brief and canvas label together."""
        for seed_key, by_node in LEGACY_AGENT_CFGS.items():
            for nid, cfgs in by_node.items():
                for i, cfg in enumerate(cfgs):
                    with self.subTest(seed=seed_key, node=nid, variant=i):
                        d = self._old_row(seed_key, {nid: cfg}, customized=True)
                        self.assertNotEqual(
                            _cfg(d, nid), _seeded(self.project, seed_key)[nid]['config']['cfg']
                        )
                        ensure_default_workflows(self.project)
                        d.refresh_from_db()
                        want = _seeded(self.project, seed_key)[nid]['config']
                        self.assertEqual(_cfg(d, nid), want['cfg'])
                        self.assertEqual(
                            next(n for n in d.nodes if n['id'] == nid)['config']['sub'], want['sub']
                        )

    def _stopped_at(self, seed_key, node_id, cfg):
        """The row a PAST UPGRADE left behind: today's node with an older cfg put back on
        it. Not `_old_row`, which strips the sources switch off every node — a row that has
        already been through an upgrade carries it."""
        d = WorkflowDefinition.objects.get(project=self.project, seed_key=seed_key)
        d.nodes = [
            {**n, 'config': {**n['config'], 'cfg': dict(cfg)}} if n['id'] == node_id else n
            for n in d.nodes
        ]
        d.customized = True
        d.save(update_fields=['nodes', 'customized'])
        return d

    def test_the_row_a_project_holds_today_reaches_the_new_brief(self):
        """THE EXISTING-PROJECTS PROOF. Changing a seeded step's `instructions` does not
        rewrite a graph that already exists: the row is recognised as unedited only by
        byte-equality with something we shipped, so the superseded brief is PINNED.

        `[-1]` is the newest pin, the shape a live project is sitting on."""
        old = LEGACY_AGENT_CFGS[DEBUG_LANE_KEY]['investigate'][-1]
        d = self._old_row(DEBUG_LANE_KEY, {'investigate': old})
        with self.assertLogs('varic.agentbuilder', level='INFO') as logs:
            ensure_default_workflows(self.project)
        d.refresh_from_db()
        cfg = _cfg(d, 'investigate')
        self.assertEqual(cfg['use_project_sources'], 'true')
        self.assertEqual(cfg['tools'], '["read_file","list_files"]')
        self.assertTrue(cfg['skills'])
        self.assertIn('Write it to be READ', cfg['instructions'])
        self.assertEqual(cfg['on_failure'], 'continue')
        self.assertFalse(d.customized, 'an upgrade is not a user edit')
        line = next(m for m in logs.output if DEBUG_LANE_KEY in m)
        self.assertIn('investigate', line)

    def test_every_seeded_agent_step_on_every_default_is_reached(self):
        for tpl in DEFAULT_WORKFLOWS:
            self._old_row(tpl['seed_key'])
        ensure_default_workflows(self.project)
        for d in WorkflowDefinition.objects.filter(project=self.project, kind='default'):
            for n in d.nodes:
                if n['type'] == 'agent':
                    self.assertEqual(
                        n['config']['cfg'].get('use_project_sources'),
                        'true',
                        f'{d.seed_key}/{n["id"]}',
                    )
                    if n['id'] in {nid for nid, _l, _s in _LENSES}:
                        continue  # a reviewer: the review layer cannot offer it tools
                    self.assertEqual(
                        n['config']['cfg'].get('tools'),
                        '["read_file","list_files"]',
                        f'{d.seed_key}/{n["id"]} still cannot read the repo',
                    )

    def test_a_node_one_byte_off_every_shipped_variant_is_skipped_and_its_siblings_upgrade(self):
        old = dict(LEGACY_AGENT_CFGS[PR_REVIEW_KEY]['group'][-1])
        old['input'] += ' '
        d = self._old_row(PR_REVIEW_KEY, {'group': old}, customized=True)
        before = _cfg(d, 'group')
        ensure_default_workflows(self.project)
        d.refresh_from_db()
        # not one byte of the user's node moved
        self.assertEqual(_cfg(d, 'group'), before, 'one byte differs: theirs')
        self.assertNotIn('tools', _cfg(d, 'group'))
        # and its siblings, which ARE byte-equal to something we shipped, moved
        self.assertEqual(_cfg(d, 'agree')['use_project_sources'], 'true')
        self.assertEqual(_cfg(d, 'agree')['tools'], '["read_file","list_files"]')
        self.assertEqual(_cfg(d, 'summary')['use_project_sources'], 'true')

    def test_a_step_a_human_turned_off_is_not_turned_back_on(self):
        """The form writes '' for off (inspectorApply.ts), and a node that carries the key
        at all is never a candidate — so a deliberate off survives every materialize."""
        d = self._old_row(DEBUG_LANE_KEY, customized=True)
        for n in d.nodes:
            if n['id'] == 'investigate':
                n['config']['cfg']['use_project_sources'] = ''
        d.save(update_fields=['nodes'])
        ensure_default_workflows(self.project)
        d.refresh_from_db()
        self.assertEqual(_cfg(d, 'investigate')['use_project_sources'], '')

    def test_running_it_twice_changes_nothing_and_says_nothing(self):
        self._old_row(
            DEBUG_LANE_KEY, {'investigate': LEGACY_AGENT_CFGS[DEBUG_LANE_KEY]['investigate'][-1]}
        )
        ensure_default_workflows(self.project)
        once = WorkflowDefinition.objects.get(project=self.project, seed_key=DEBUG_LANE_KEY)
        with self.assertNoLogs('varic.agentbuilder', level='INFO'):
            ensure_default_workflows(self.project)
        twice = WorkflowDefinition.objects.get(project=self.project, seed_key=DEBUG_LANE_KEY)
        self.assertEqual(once.nodes, twice.nodes)
        self.assertEqual(once.version, twice.version)

    def test_the_upgrade_bumps_updated_at(self):
        d = self._old_row(DEBUG_LANE_KEY)
        before = WorkflowDefinition.objects.get(pk=d.pk).updated_at
        ensure_default_workflows(self.project)
        self.assertGreater(WorkflowDefinition.objects.get(pk=d.pk).updated_at, before)

    def test_a_human_save_between_the_read_and_the_write_wins(self):
        """The lost-update race: the list endpoint reads the row, a PUT lands, the upgrade
        writes. The write is conditional on the version it read, so the human's graph
        stands and no upgrade is reported for it."""
        d = self._old_row(DEBUG_LANE_KEY)
        mine = [{'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}}]
        real = default_workflows._upgrade_seeded_agent_steps

        def racing(stored, seeded, legacy, materialize):
            out = real(stored, seeded, legacy, materialize)
            human = WorkflowDefinition.objects.get(pk=d.pk)
            human.nodes, human.version, human.customized = mine, human.version + 1, True
            human.save(update_fields=['nodes', 'version', 'customized'])
            return out

        with (
            patch.object(default_workflows, '_upgrade_seeded_agent_steps', racing),
            self.assertNoLogs('varic.agentbuilder', level='INFO'),
        ):
            ensure_default_workflows(self.project)
        d.refresh_from_db()
        self.assertEqual(d.nodes, mine, "the human's save was overwritten")


class TheTOOLLISTIsBroughtForwardToo(TestCase):
    """`tools` changed VALUE rather than appearing, so `_ADDITIVE_KEYS` cannot carry it —
    and without something that can, the row every live project holds keeps `["read_file"]`
    forever.

    THE TIE THIS CANNOT WIN IS PINNED HERE TOO. A row that predates `list_files` and a row
    where a human unticked it are the same bytes; the older row wins, and the last case
    fences what that costs by proving every OTHER edited list is left exactly alone.
    """

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')
        ensure_default_workflows(self.project)

    def _shipped_before_list_files(self, seed_key=DEBUG_LANE_KEY, tools='["read_file"]'):
        """The row as a project seeded before this change holds it — every agent step's
        tool list back to the value the seed shipped, and nothing else touched."""
        d = WorkflowDefinition.objects.get(project=self.project, seed_key=seed_key)
        nodes = []
        for n in d.nodes:
            cfg = dict((n.get('config') or {}).get('cfg') or {})
            if 'tools' in cfg:
                cfg['tools'] = tools
            nodes.append({**n, 'config': {**n['config'], 'cfg': cfg}})
        d.nodes, d.customized = nodes, True
        d.save(update_fields=['nodes', 'customized'])
        return d

    def test_an_existing_row_gains_the_listing_it_was_never_seeded_with(self):
        d = self._shipped_before_list_files()
        ensure_default_workflows(self.project)
        d.refresh_from_db()
        self.assertEqual(_cfg(d, 'investigate')['tools'], '["read_file","list_files"]')

    def test_it_reaches_every_default_that_reads_the_repo(self):
        for tpl in DEFAULT_WORKFLOWS:
            self._shipped_before_list_files(tpl['seed_key'])
        ensure_default_workflows(self.project)
        for tpl in DEFAULT_WORKFLOWS:
            d = WorkflowDefinition.objects.get(project=self.project, seed_key=tpl['seed_key'])
            for n in d.nodes:
                cfg = n['config'].get('cfg') or {}
                if 'tools' in cfg:
                    self.assertIn('list_files', cfg['tools'], f'{tpl["seed_key"]}/{n["id"]}')

    def test_a_row_that_also_predates_on_failure_still_gets_there(self):
        """The two additive changes shipped a day apart, so the row a live project holds is
        BOTH generations old. Baselines built by dropping one at a time and never together
        match it nowhere."""
        d = self._shipped_before_list_files()
        d.nodes = [
            {
                **n,
                'config': {
                    **n['config'],
                    'cfg': {
                        k: v for k, v in (n['config'].get('cfg') or {}).items() if k != 'on_failure'
                    },
                },
            }
            for n in d.nodes
        ]
        d.save(update_fields=['nodes'])
        ensure_default_workflows(self.project)
        d.refresh_from_db()
        self.assertEqual(_cfg(d, 'investigate')['tools'], '["read_file","list_files"]')
        self.assertEqual(_cfg(d, 'investigate')['on_failure'], 'continue')

    def test_a_hand_edited_tool_list_is_left_exactly_alone(self):
        """Everything a person can do to a tool list except untick this one id."""
        for hand in (
            '[]',
            '["list_files"]',
            '["read_file","grep_code"]',
            '["list_files","read_file"]',
            'not json at all',
        ):
            with self.subTest(tools=hand):
                d = self._shipped_before_list_files(tools=hand)
                before = _cfg(d, 'investigate')
                ensure_default_workflows(self.project)
                d.refresh_from_db()
                self.assertEqual(_cfg(d, 'investigate'), before)
