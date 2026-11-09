"""Predefined system workflows: "Review PR" + "Fix PR comments" auto-materialize
(Active, non-deletable) in EVERY project on list view; "varic in Slack" joins them
once Slack is connected (or on an incoming mention) — all with no backfill. Plus
the channel-allowlist parse that tolerates the web form's comma-separated string."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase

from ..default_workflows import (
    DEBUG_LANE_KEY,
    FIX_PR_COMMENTS_KEY,
    POINTER_KEY,
    PR_REVIEW_KEY,
    SLACK_MENTION_KEY,
    ensure_default_workflows,
)
from ..fixtures import project_for
from ..models import Connection, Skill, WorkflowDefinition, skills_for
from ..run_builder import _anthropic_key
from ..tasks import _allowed_channels

BASE = '/api/agent/workflow'


class EnsureDefaultsTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')

    def test_all_defaults_materialize_without_any_connection(self):
        # Every default ships in every project, Slack included (2026-09-02). The Slack
        # card used to wait for a connection, which meant the one surface that would have
        # TOLD you Slack existed only appeared after you had already set it up.
        defaults = ensure_default_workflows(self.project)
        self.assertEqual(
            [d.seed_key for d in defaults],
            [SLACK_MENTION_KEY, PR_REVIEW_KEY, FIX_PR_COMMENTS_KEY, POINTER_KEY, DEBUG_LANE_KEY],
        )
        for d in defaults:
            self.assertEqual(d.kind, WorkflowDefinition.Kind.DEFAULT)
            self.assertTrue(d.is_active)
            self.assertFalse(d.deletable)
            self.assertEqual(d.owner, self.project.owner)

    def test_every_step_gets_its_OWN_rubric(self):
        """Shipping `skills: '[]'` meant every default PR review ran with no rubric at
        all. Then it ran with the SAME rubric on every step, which is the same defect one
        level up: three lenses that share a brief are one lens billed three times.

        Each step names the project's own row for the skill its template asked for."""
        import json

        from ..default_workflows import _GROUPING, _LENSES, _PIPELINE

        defaults = ensure_default_workflows(self.project)
        pr = next(d for d in defaults if d.seed_key == PR_REVIEW_KEY)
        by_id = {n['id']: n for n in pr.nodes}
        want = (
            {_GROUPING[0]: _GROUPING[2]}
            | {nid: skill for nid, _l, skill in _LENSES}
            | {nid: skill for nid, _l, skill, _s, _e in _PIPELINE}
        )
        for node_id, skill_name in want.items():
            selected = json.loads(by_id[node_id]['config']['cfg']['skills'])
            row = skills_for(self.project).get(name=skill_name)
            # Ints, not strings: the id is compared against the skill rows' numeric ids
            # in both the API and the canvas, and storing it as a string is what rendered
            # a picked skill as the literal 'Skill #25'.
            self.assertEqual(selected, [row.id], f'{node_id} should carry {skill_name!r}')
        self.assertEqual(
            len(set(want.values())),
            len(want),
            'no two steps share a rubric — that is one lens billed N times',
        )

    def test_the_seed_instruction_never_reaches_the_canvas(self):
        """`_seed_skill` names a skill for materialization to resolve. It is not node
        config, and a canvas that round-trips it would save it back as if it were."""
        defaults = ensure_default_workflows(self.project)
        pr = next(d for d in defaults if d.seed_key == PR_REVIEW_KEY)
        for n in pr.nodes:
            self.assertNotIn('_seed_skill', (n.get('config') or {}).get('cfg') or {})

    def test_a_deliberate_skill_selection_is_never_overwritten(self):
        """Seeding fills an EMPTY selection only. A user who picked their own lenses (or
        removed one to cut spend) keeps that choice across a resync."""
        import json

        ensure_default_workflows(self.project)
        d = WorkflowDefinition.objects.get(project=self.project, seed_key=PR_REVIEW_KEY)
        nodes = [dict(n) for n in d.nodes]
        for n in nodes:
            if n['id'] == 'correctness':
                n['config'] = {**n['config'], 'cfg': {**n['config']['cfg'], 'skills': '["99"]'}}
        d.nodes = nodes
        d.customized = True
        d.save(update_fields=['nodes', 'customized'])

        ensure_default_workflows(self.project, resync=True)
        d.refresh_from_db()
        lens = next(n for n in d.nodes if n['id'] == 'correctness')
        self.assertEqual(json.loads(lens['config']['cfg']['skills']), ['99'])

    def test_slack_agents_are_not_seeded_with_the_review_rubric(self):
        """Seeding fills ANY agent node whose selection is empty, and the Slack workflow's
        two agent nodes declare no `skills` key at all — so `cfg.get('skills')` is None and
        they matched. An agent answering a question in a thread was carrying the whole
        PR-review rubric (report file:line, a failure scenario, quoted evidence, a
        severity) in its system prompt. The rubric belongs to the review template only."""
        import json

        Connection.objects.create(
            workspace=self.project.workspace, owner=self.user, integration='slack', name='ws'
        )
        defaults = ensure_default_workflows(self.project)
        slack = next(d for d in defaults if d.seed_key == SLACK_MENTION_KEY)

        agents = [n for n in slack.nodes if n['type'] == 'agent']
        self.assertEqual(
            {n['id'] for n in agents},
            # `dar_investigate` joined the two answer steps when the debug lane stopped
            # dead-ending — under that name because the lane is a STAMP of the standalone
            # default and carries the ids the transform produces. It matters MORE to this
            # test than the two answer steps do, not less: it is the one agent step in the
            # graph that reads code, so a PR-review rubric leaking into its brief would
            # tell a debugging step to report severities and file:line findings about a
            # diff it was never given. (It has a rubric of its own — `Postmortem` — which
            # is why the assertion below is per-step rather than "no agent has skills".)
            {'respond', 'summarize', 'dar_investigate'},
            'the Slack graph should still have exactly its three agent steps',
        )
        # `respond` carries one of its own now — "Answer in a thread", the two-register
        # contract that lets ONE call write the plain reply and the technical half behind
        # the button. So the assertion is what it always meant rather than "no skills": no
        # step in this graph is handed a REVIEW rubric.
        review_rubrics = set(
            skills_for(self.project)
            .filter(
                name__in=['PR Review', 'Security Review', 'Code Structure Review'],
            )
            .values_list('id', flat=True)
        )
        own = {'dar_investigate': 'Postmortem', 'respond': 'Answer in a thread'}
        for n in agents:
            selected = json.loads(n['config']['cfg'].get('skills') or '[]')
            self.assertFalse(
                review_rubrics & set(selected),
                f'the {n["id"]!r} step was seeded a review rubric — a thread is not a diff',
            )
            if n['id'] not in own:
                self.assertEqual(
                    selected,
                    [],
                    f'the {n["id"]!r} step was seeded skills {selected} it never asked for',
                )
                continue
            self.assertEqual(
                [Skill.objects.get(id=s).name for s in selected],
                [own[n['id']]],
                f'the {n["id"]!r} step lost its own output contract',
            )

    def test_connecting_slack_changes_nothing_about_the_roster(self):
        # The Slack default is already there; connecting only makes it fire.
        Connection.objects.create(
            workspace=self.project.workspace, owner=self.user, integration='slack', name='ws'
        )
        defaults = ensure_default_workflows(self.project)
        self.assertEqual(
            [d.seed_key for d in defaults],
            [SLACK_MENTION_KEY, PR_REVIEW_KEY, FIX_PR_COMMENTS_KEY, POINTER_KEY, DEBUG_LANE_KEY],
        )

    def test_slack_default_survives_connection_loss(self):
        # Disconnecting Slack must not retract the card — the row persists and simply
        # stops being reachable by a mention.
        c = Connection.objects.create(
            workspace=self.project.workspace, owner=self.user, integration='slack', name='ws'
        )
        ensure_default_workflows(self.project)
        c.delete()
        keys = [d.seed_key for d in ensure_default_workflows(self.project)]
        self.assertIn(SLACK_MENTION_KEY, keys)

    def test_idempotent_one_row(self):
        ensure_default_workflows(self.project)
        ensure_default_workflows(self.project)
        for key in (PR_REVIEW_KEY, FIX_PR_COMMENTS_KEY):
            self.assertEqual(
                WorkflowDefinition.objects.filter(project=self.project, seed_key=key).count(), 1
            )

    def test_does_not_clobber_user_edits(self):
        d = ensure_default_workflows(self.project)[0]
        d.nodes = [{'id': 'start', 'type': 'trigger'}]  # user trimmed the graph
        d.is_active = False
        d.save()
        again = ensure_default_workflows(self.project)[0]  # no resync
        self.assertEqual(again.id, d.id)
        self.assertEqual(again.nodes, [{'id': 'start', 'type': 'trigger'}])
        self.assertFalse(again.is_active)

    def test_resync_overwrites_graph_but_preserves_active_toggle(self):
        d = ensure_default_workflows(self.project)[0]
        d.nodes = [{'id': 'x', 'type': 'trigger'}]
        d.is_active = False
        d.save()
        again = ensure_default_workflows(self.project, resync=True)[0]
        self.assertGreater(len(again.nodes), 1)  # graph restored from template
        self.assertFalse(again.is_active)  # user's toggle untouched

    def test_resync_skips_customized(self):
        d = ensure_default_workflows(self.project)[0]
        d.nodes = [{'id': 'mine', 'type': 'trigger'}]
        d.customized = True
        d.save()
        again = ensure_default_workflows(self.project, resync=True)[0]
        self.assertEqual(again.nodes, [{'id': 'mine', 'type': 'trigger'}])  # NOT clobbered


class ListMaterializesTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')
        self.client = Client()
        self.client.force_login(self.user)

    def test_every_default_is_listed_without_any_connection(self):
        # The listing is the discovery surface: a project with nothing connected still
        # sees every card, "varic in Slack" included (2026-09-02).
        rows = self.client.get(f'{BASE}/definitions/?project_id={self.project.id}').json()
        defaults = [r for r in rows if r.get('kind') == 'default']
        self.assertEqual(
            sorted(r['name'] for r in defaults),
            ['Debug a report', 'Fix PR comments', 'Review PR', 'Varic Pointer', 'varic in Slack'],
        )
        for r in defaults:
            self.assertFalse(r['deletable'])
            self.assertTrue(r['is_active'])

    def test_slack_default_is_listed_the_same_once_connected(self):
        Connection.objects.create(
            workspace=self.project.workspace, owner=self.user, integration='slack', name='ws'
        )
        rows = self.client.get(f'{BASE}/definitions/?project_id={self.project.id}').json()
        defaults = [r for r in rows if r.get('kind') == 'default']
        self.assertEqual(len(defaults), 5)  # + "Debug a report" (cloud only)
        slack = [r for r in defaults if r['name'] == 'varic in Slack']
        self.assertEqual(len(slack), 1)
        self.assertFalse(slack[0]['deletable'])
        self.assertTrue(slack[0]['is_active'])


class AnthropicKeyFallbackTests(TestCase):
    """Workflow LLM nodes spend the project's own key and nothing else: a key in this
    process's environment is the operator's and never pays for a project (R577)."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')

    def test_a_key_in_the_environment_never_pays(self):
        with patch.dict('os.environ', {'ANTHROPIC_API_KEY': 'sk-global'}):
            self.assertIsNone(_anthropic_key(self.project))

    def test_project_connection_wins_over_env(self):
        c = Connection.objects.create(
            project=self.project, owner=self.user, integration='anthropic', name='a'
        )
        c.secret_config = {'api_key': 'sk-project'}
        c.save()
        with patch.dict('os.environ', {'ANTHROPIC_API_KEY': 'sk-global'}):
            self.assertEqual(_anthropic_key(self.project), 'sk-project')

    def test_none_when_no_key_anywhere(self):
        import os

        with patch.dict('os.environ', {}, clear=False):
            os.environ.pop('ANTHROPIC_API_KEY', None)
            self.assertIsNone(_anthropic_key(self.project))


class SlackGraphFailurePathTests(SimpleTestCase):
    """The fix/build lane never ends in silence: launch_run has on_failure=continue
    and a 'failure' edge back to the reply node, so a run that can't START still
    posts to the thread."""

    def test_fix_node_routes_failure_to_reply(self):
        from ..default_workflows import _SLACK_EDGES, _SLACK_NODES

        fix = next(n for n in _SLACK_NODES if n['id'] == 'fix')
        self.assertEqual(fix['config']['cfg'].get('on_failure'), 'continue')
        fail_edges = [
            e for e in _SLACK_EDGES if e['source'] == 'fix' and e.get('branch') == 'failure'
        ]
        self.assertEqual(len(fail_edges), 1)
        self.assertEqual(fail_edges[0]['target'], 'fixreply')


class AllowedChannelsParseTests(SimpleTestCase):
    def test_list(self):
        self.assertEqual(_allowed_channels({'channels': ['C1', ' C2 ']}), ['C1', 'C2'])

    def test_comma_string_from_web_form(self):
        self.assertEqual(_allowed_channels({'channels': 'C1, C2 ,C3'}), ['C1', 'C2', 'C3'])

    def test_space_string(self):
        self.assertEqual(_allowed_channels({'channels': 'C1 C2'}), ['C1', 'C2'])

    def test_empty_denies(self):
        self.assertEqual(_allowed_channels({}), [])
        self.assertEqual(_allowed_channels({'channels': ''}), [])

    def test_star(self):
        self.assertIn('*', _allowed_channels({'channels': '*'}))


class MentionAutoMaterializesTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')
        conn = Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='slack',
            name='ws',
            public_config={'team_id': 'T1', 'channels': 'C1'},
        )  # web-form string
        conn.secret_config = {'bot_token': 'xoxb-1'}
        conn.save()

    def test_mention_fires_default_even_if_never_listed(self):
        from ..tasks import process_slack_mention

        # no workflow rows exist yet for this project
        self.assertEqual(WorkflowDefinition.objects.filter(project=self.project).count(), 0)
        event = {
            'team_id': 'T1',
            'channel': 'C1',
            'ts': '9',
            'user': 'U1',
            'text': '@varic fix it',
            'event_id': 'E1',
        }
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            C.return_value.replies.return_value = []
            process_slack_mention(event)
        # the default got materialized AND fired
        self.assertEqual(
            WorkflowDefinition.objects.filter(
                project=self.project, seed_key=SLACK_MENTION_KEY
            ).count(),
            1,
        )
        run.delay.assert_called_once()
