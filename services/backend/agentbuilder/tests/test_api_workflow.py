"""Tests for the workflow API (WS-C) — registry, definition CRUD, runs, gate.

Session-auth endpoints under /api/agent/workflow/. The live PR-review trigger
(real GitHub + model) isn't exercised here — these pin the wire surface + the
ownership/credential guards. The graph behavior itself is covered end-to-end in
test_pr_review_graph.py.
"""

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from agentbuilder.fixtures import project_for
from agentbuilder.models import WorkflowDefinition, WorkflowRun

BASE = '/api/agent/workflow'


class _Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.other = User.objects.create_user(username='other', password='pw')
        self.project = project_for(self.user, name='varic', github_repo='o/r')
        self.client = Client()
        self.client.force_login(self.user)

    def _def_payload(self, **over):
        p = {
            'project_id': self.project.id,
            'name': 'PR review',
            'nodes': [
                {'id': 'trigger', 'type': 'trigger'},
                {'id': 'review', 'type': 'review', 'config': {'diff': '{{ trigger.diff }}'}},
            ],
            'edges': [{'source': 'trigger', 'target': 'review'}],
        }
        p.update(over)
        return p


class RegistryTests(_Base):
    def test_registry_includes_queries(self):
        resp = self.client.get(f'{BASE}/registry/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn('queries', body)
        self.assertIn('triggers', body)
        # GitHub's pr.opened trigger is present (palette is server-driven).
        self.assertTrue(any(t['id'] == 'pr.opened' for t in body['triggers']))


class TemplatesTests(_Base):
    def test_templates_return_real_seed_graphs(self):
        resp = self.client.get(f'{BASE}/templates/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        keys = {t['key'] for t in body}
        self.assertEqual(keys, {'pr_review', 'db_triage'})
        pr = next(t for t in body if t['key'] == 'pr_review')
        self.assertTrue(any(n['type'] == 'review' for n in pr['nodes']))
        self.assertTrue(pr['edges'])


class DefinitionCrudTests(_Base):
    def _create(self, **over):
        return self.client.post(
            f'{BASE}/definitions/', data=self._def_payload(**over), content_type='application/json'
        )

    def test_create_persists_a_graph(self):
        resp = self._create()
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['name'], 'PR review')
        self.assertEqual(body['version'], 1)
        self.assertEqual(len(body['nodes']), 2)
        self.assertEqual(body['edges'][0]['target'], 'review')
        self.assertTrue(WorkflowDefinition.objects.filter(id=body['id'], owner=self.user).exists())

    def test_list_and_get(self):
        wid = self._create().json()['id']
        lst = self.client.get(f'{BASE}/definitions/?project_id={self.project.id}').json()
        # the list also auto-materializes the predefined default(s); the user's
        # created workflow is the only non-default row.
        user_rows = [r for r in lst if r.get('kind') != 'default']
        self.assertEqual(len(user_rows), 1)
        self.assertEqual(user_rows[0]['id'], wid)
        got = self.client.get(f'{BASE}/definitions/{wid}/').json()
        self.assertEqual(got['id'], wid)

    def test_update_bumps_version(self):
        wid = self._create().json()['id']
        payload = self._def_payload(name='renamed')
        resp = self.client.put(
            f'{BASE}/definitions/{wid}/', data=payload, content_type='application/json'
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['name'], 'renamed')
        self.assertEqual(body['version'], 2)

    def test_delete(self):
        wid = self._create().json()['id']
        resp = self.client.delete(f'{BASE}/definitions/{wid}/')
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(WorkflowDefinition.objects.filter(id=wid).exists())

    def test_other_user_cannot_see_or_edit(self):
        wid = self._create().json()['id']
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(f'{BASE}/definitions/{wid}/').status_code, 404)
        self.assertEqual(self.client.delete(f'{BASE}/definitions/{wid}/').status_code, 404)


class RunViewTests(_Base):
    def _run(self, **over):
        fields = dict(
            owner=self.user,
            project=self.project,
            spec={'nodes': [], 'edges': []},
            trigger_payload={'repo': 'o/r'},
            status=WorkflowRun.Status.AWAITING_APPROVAL,
        )
        fields.update(over)
        return WorkflowRun.objects.create(**fields)

    def test_run_detail_returns_node_runs(self):
        run = self._run()
        run.node_runs.create(
            node_id='gate',
            node_type='gate',
            status='awaiting_approval',
            outputs={'proposals': [{'capability': 'post_comment'}]},
        )
        resp = self.client.get(f'{BASE}/runs/{run.id}/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['status'], 'awaiting_approval')
        self.assertEqual(body['node_run_count'], 1)
        self.assertEqual(body['node_runs'][0]['node_id'], 'gate')

    def test_list_runs_scoped_to_project(self):
        self._run()
        lst = self.client.get(f'{BASE}/runs/?project_id={self.project.id}').json()
        self.assertEqual(len(lst), 1)

    def test_other_user_cannot_fetch_run(self):
        run = self._run()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(f'{BASE}/runs/{run.id}/').status_code, 404)


class GuardTests(_Base):
    def test_trigger_without_github_token_409(self):
        resp = self.client.post(
            f'{BASE}/pr-review/?project_id={self.project.id}&repo=o/r&pr_number=42'
        )
        self.assertEqual(resp.status_code, 409)

    def _machine_parked_run(self, node_type):
        """A definition-backed run parked on a MACHINE, not on a human."""
        from ..models import NodeRun, WorkflowDefinition

        d = WorkflowDefinition.objects.create(
            owner=self.user, project=self.project, name='wf', nodes=[], edges=[]
        )
        run = WorkflowRun.objects.create(
            owner=self.user,
            project=self.project,
            definition=d,
            spec={'nodes': [], 'edges': []},
            status=WorkflowRun.Status.AWAITING_APPROVAL,
        )
        NodeRun.objects.create(
            run=run,
            node_id='deliver',
            node_type=node_type,
            status=NodeRun.Status.AWAITING_APPROVAL,
        )
        return run

    def test_gate_approve_refuses_an_await_tickets_park(self):
        """`await_tickets` parks on the RUNNER, exactly as `launch_run` does, but the guard
        named only `launch_run` — so a human could settle it from the UI.

        That is not merely premature: it bypasses the exactly-once CAS on the NodeRun's
        AWAITING_APPROVAL -> DONE transition, which is the only thing making a multi-ticket
        wait resume once. Settling it by hand leaves every WorkflowRunCallback still PENDING
        with no parked node left to find, so the runner's real completions land on nothing
        and the node publishes a pull request nobody delivered.
        """
        run = self._machine_parked_run('await_tickets')
        resp = self.client.post(
            f'{BASE}/runs/{run.id}/gate/approve/',
            data={'approved_indices': [0]},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 409)
        self.assertIn('runner', resp.json()['detail'].lower())

    def test_gate_approve_still_refuses_a_launch_run_park(self):
        run = self._machine_parked_run('launch_run')
        resp = self.client.post(
            f'{BASE}/runs/{run.id}/gate/approve/',
            data={'approved_indices': [0]},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 409)

    def test_gate_approve_on_non_awaiting_run_409(self):
        run = WorkflowRun.objects.create(
            owner=self.user,
            project=self.project,
            spec={'nodes': [], 'edges': []},
            status=WorkflowRun.Status.DONE,
        )
        resp = self.client.post(
            f'{BASE}/runs/{run.id}/gate/approve/',
            data={'approved_indices': [0]},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 409)


class VerdictValidationTests(_Base):
    """F10: `GateDecision.verdict` is an unconstrained str and `build_review` used
    `VERDICT_EVENT.get(verdict, 'COMMENT')` — so 'Approve' or 'REQUEST_CHANGES', the two
    spellings a caller is most likely to send, silently posted a plain COMMENT and the API
    answered 200. A human who asked to BLOCK a PR was recorded as saying 'looks fine'.
    Validated at the ROUTE, before anything can reach GitHub."""

    def _awaiting_run(self):
        return WorkflowRun.objects.create(
            owner=self.user,
            project=self.project,
            spec={'nodes': [], 'edges': []},
            status=WorkflowRun.Status.AWAITING_APPROVAL,
        )

    def _approve(self, run, verdict):
        return self.client.post(
            f'{BASE}/runs/{run.id}/gate/approve/',
            data={'approved_indices': [0], 'verdict': verdict},
            content_type='application/json',
        )

    def test_unknown_verdict_is_400_listing_the_valid_values(self):
        resp = self._approve(self._awaiting_run(), 'lgtm')
        self.assertEqual(resp.status_code, 400)
        detail = resp.json()['detail']
        self.assertIn('lgtm', detail)
        for valid in ('comment', 'approve', 'request_changes'):
            self.assertIn(valid, detail)

    def test_a_recognised_verdict_in_the_wrong_case_is_not_rejected(self):
        """Normalisation, not pedantry: 'REQUEST_CHANGES' is a real verdict and must be
        honoured — it just must not become a COMMENT. It gets past validation and fails
        later for an unrelated reason (this run has no gate), which is the point."""
        resp = self._approve(self._awaiting_run(), 'REQUEST_CHANGES')
        self.assertNotEqual(resp.status_code, 400)

    def test_an_empty_verdict_is_still_allowed(self):
        """None/'' means 'let suggest_verdict decide' and must stay allowed."""
        resp = self.client.post(
            f'{BASE}/runs/{self._awaiting_run().id}/gate/approve/',
            data={'approved_indices': [0]},
            content_type='application/json',
        )
        self.assertNotEqual(resp.status_code, 400)


class DefaultWorkflowProtectionTests(_Base):
    """A 'default' (system-seeded) workflow — e.g. the Slack '@varic …' handler —
    is shown but cannot be deleted; a normal 'user' workflow deletes freely."""

    def _make(self, kind):
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[{'id': 'trigger', 'type': 'trigger'}],
            edges=[],
            kind=kind,
            seed_key='slack_mention' if kind == 'default' else '',
        )

    def test_default_workflow_delete_is_403(self):
        d = self._make('default')
        resp = self.client.delete(f'{BASE}/definitions/{d.id}/')
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(WorkflowDefinition.objects.filter(id=d.id).exists())

    def test_user_workflow_deletes(self):
        d = self._make('user')
        self.assertEqual(self.client.delete(f'{BASE}/definitions/{d.id}/').status_code, 200)
        self.assertFalse(WorkflowDefinition.objects.filter(id=d.id).exists())

    def test_row_exposes_deletable_flag(self):
        default_d = self._make('default')
        user_d = self._make('user')
        rows = {
            r['id']: r
            for r in self.client.get(f'{BASE}/definitions/?project_id={self.project.id}').json()
        }
        self.assertEqual(rows[default_d.id]['kind'], 'default')
        self.assertFalse(rows[default_d.id]['deletable'])
        self.assertTrue(rows[user_d.id]['deletable'])


class SkillReturnsRoundTripTests(_Base):
    """A declared shape must survive a human editing the skill (R167).

    Cloud mirror of orchestrator.tests.test_skill_returns_roundtrip. `SkillIn.returns`
    defaulted to `[]` on both planes, and the skills editor PUT only
    {name, description, body} — so a rename cleared the shape that decides whether the
    step reviews anything. Absent must mean "leave it alone", not "empty".
    """

    SHAPE = ['findings[]', 'file', 'line:number']

    def _mk(self, returns=None):
        r = self.client.post(
            f'{BASE}/skills/',
            data={
                'project_id': self.project.id,
                'name': 'Lens',
                'description': 'd',
                'body': 'b',
                'returns': self.SHAPE if returns is None else returns,
            },
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def _get(self, skill_id):
        rows = self.client.get(f'{BASE}/skills/?project_id={self.project.id}').json()
        return next(s for s in rows if s['id'] == skill_id)

    def test_created_with_a_shape_it_comes_back_with_one(self):
        self.assertEqual(self._mk()['returns'], self.SHAPE)

    def test_an_edit_that_never_mentions_returns_leaves_the_shape_alone(self):
        s = self._mk()
        r = self.client.put(
            f'{BASE}/skills/{s["id"]}/',
            data={
                'project_id': self.project.id,
                'name': 'Lens renamed',
                'description': 'd',
                'body': 'b2',
            },
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            self._get(s['id'])['returns'],
            self.SHAPE,
            'renaming a skill wiped the shape that makes it a reviewer',
        )
        self.assertEqual(self._get(s['id'])['name'], 'Lens renamed')

    def test_sending_a_shape_replaces_it_and_an_empty_list_clears_it(self):
        s = self._mk()
        self.client.put(
            f'{BASE}/skills/{s["id"]}/',
            data={
                'project_id': self.project.id,
                'name': 'Lens',
                'description': 'd',
                'body': 'b',
                'returns': ['groups[]', 'name'],
            },
            content_type='application/json',
        )
        self.assertEqual(self._get(s['id'])['returns'], ['groups[]', 'name'])
        self.client.put(
            f'{BASE}/skills/{s["id"]}/',
            data={
                'project_id': self.project.id,
                'name': 'Lens',
                'description': 'd',
                'body': 'b',
                'returns': [],
            },
            content_type='application/json',
        )
        self.assertEqual(self._get(s['id'])['returns'], [])

    def test_the_seeded_lenses_actually_STORE_their_declared_shape(self):
        """`default_skills.py` here has carried a `returns` key since the lens rebuild
        and `ensure_default_skills` dropped it — there was no column. Declared data that
        nothing reads is worse than absent data: it reads as if the plane supports it."""
        rows = self.client.get(f'{BASE}/skills/?project_id={self.project.id}').json()
        pr = next(s for s in rows if s['name'] == 'PR Review')
        self.assertIn('findings[]', pr['returns'])
