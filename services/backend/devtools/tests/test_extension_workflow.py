"""Build as a workflow trigger: the Pointer graph, end to end through the real engine.

The graph is three steps behind a trigger now (EVIDENCE_THROUGH_PLAN §4): queue — which
writes the per-mark ledger and mints the ONE envelope ticket — then report, then the
general runner-wait. There is no resolver node: the coding agent resolves, on the
runner's clock, so nothing here fakes a model because nothing here calls one.

What these pin:

  * an accepted Build reaches the arc THROUGH the engine — one WorkflowRun, a real
    NodeRun per node, the envelope queued and the ledger written exactly as the direct
    celery path writes them;
  * the tail is genuinely customer-editable: a Slack step a customer adds binds
    `{{ report.summary }}` and receives it, with no code shipped by us;
  * a project with no active Pointer workflow still builds — the arc's celery task is
    the fallback, so deactivating the definition is a real rollback;
  * a build is scoped to its own project, and re-entry never spends a second paid run.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_workflow
"""

import json
import os
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase

from agentbuilder import extension_trigger, run_builder
from agentbuilder.default_workflows import POINTER_KEY, POINTER_TRIGGER, ensure_default_workflows
from agentbuilder.exec_extension import ExtensionNodeError
from agentbuilder.models import NodeRun, WorkflowDefinition, WorkflowRun
from devtools.factories import give_github
from devtools.models import (
    DevToolsTicket,
    ExtensionBuild,
    ExtensionToken,
    ExtensionVerdict,
    Project,
    ProjectSiteOrigin,
    Workspace,
    WorkspaceMembership,
)
from devtools.tests.test_extension_arc import ArcTestCase, entry, packet
from devtools.tests.test_extension_ingest import BUILDS_URL
from devtools.tests.test_extension_ingest import ORIGIN as INGEST_ORIGIN
from devtools.tests.test_extension_ingest import packet as ingest_packet


class PointerWorkflowTestCase(ArcTestCase):
    """ArcTestCase gives the project, credential and packet helpers. This adds the graph
    on top, and drives it through `run_definition` — the same entry point the celery task
    uses, so the engine under test is the real one and not a stand-in."""

    def setUp(self):
        super().setUp()
        ensure_default_workflows(self.project)
        self.definition = WorkflowDefinition.objects.get(project=self.project, seed_key=POINTER_KEY)

    def make_build(self, body=None):
        body = body or packet([entry('e_1', ['t_1'])], ['t_1'])
        return ExtensionBuild.objects.create(
            project=self.project,
            created_by=self.user,
            build_id=body['build_id'],
            idempotency_key=body['idempotency_key'],
            origin=body['site']['origin'],
            page_url=body['page']['url'],
            page_path=body['page']['path'],
            packet=body,
            packet_bytes=len(str(body)),
            routes=[
                {
                    'route_id': 'r_0',
                    'path': body['page']['path'],
                    'entry_ids': [e['entry_id'] for e in body['entries']],
                }
            ]
            if body['entries']
            else [],
        )

    def deliver(self, build, *, pr_url: str, status=None):
        """Play the runner: complete the coding Run for this build's tickets."""
        from agentbuilder.tasks import resume_workflow_from_run
        from devtools.models import ExtensionVerdict, Run, RunJob

        tickets = [
            row.ticket_id for row in ExtensionVerdict.objects.filter(build=build) if row.ticket_id
        ]
        run = Run.objects.create(
            owner=self.user,
            project=self.project,
            status=status or Run.Status.DONE,
            pr_url=pr_url,
        )
        for ticket_id in dict.fromkeys(tickets):
            RunJob.objects.create(
                run=run,
                ticket_id=ticket_id,
                owner=self.user,
                project=self.project,
                status=RunJob.Status.DONE,
                pr_url=pr_url,
            )
        resume_workflow_from_run(run.id)
        return run

    def run_graph(self, build, definition=None):
        run = run_builder.run_definition(
            definition or self.definition,
            owner=self.user,
            project=self.project,
            trigger_payload=extension_trigger.payload_for(build),
        )
        build.refresh_from_db()
        return run


class PointerDefaultShipsTests(PointerWorkflowTestCase):
    def test_every_project_gets_an_active_editable_pointer_workflow(self):
        d = self.definition
        self.assertEqual(d.kind, WorkflowDefinition.Kind.DEFAULT)
        self.assertTrue(d.is_active)
        self.assertEqual(d.name, 'Varic Pointer')
        self.assertEqual(
            [n['type'] for n in d.nodes],
            [
                'trigger',
                # `resolve_marks` sat here until 2026-08-27 and was REMOVED
                # (EVIDENCE_THROUGH_PLAN §2): the coding agent resolves. A saved graph
                # that still holds it keeps running — the type is a passthrough.
                'queue_changes',
                'report_build',
                # LAST, and it is what puts the pull request in the run's own activity:
                # a GENERAL runner-wait parked on the ticket the queue step made. Last
                # because R187 forbids holding the rest of the graph behind the runner.
                'await_tickets',
            ],
        )
        self.assertEqual(d.nodes[0]['config']['cfg']['trigger'], POINTER_TRIGGER)

    def test_materialization_is_get_or_create_so_a_customer_edit_survives(self):
        d = self.definition
        d.nodes = d.nodes + [{'id': 'mine', 'type': 'action', 'config': {'cfg': {}}}]
        d.customized = True
        d.save(update_fields=['nodes', 'customized'])

        ensure_default_workflows(self.project)  # the hot path runs on every list call
        d.refresh_from_db()
        self.assertEqual(len(d.nodes), 5, 'a customer edit was clobbered by re-materialization')


class PointerRunsTheArcTests(PointerWorkflowTestCase):
    def test_a_build_reaches_the_arc_through_the_engine(self):
        build = self.make_build()
        run = self.run_graph(build)

        # PARKED, not done: the envelope exists, and the pull request is the runner's to
        # open — the run stays open until it does.
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        self.assertEqual(build.status, ExtensionBuild.Status.DONE)

        for node_id in ('queue', 'report'):
            self.assertEqual(
                NodeRun.objects.get(run=run, node_id=node_id).status, NodeRun.Status.DONE
            )
        queue = NodeRun.objects.get(run=run, node_id='queue')
        self.assertEqual(queue.outputs['build_id'], build.build_id)
        self.assertEqual(queue.outputs['queued'], 1)
        self.assertEqual(queue.outputs['ticket_ids'], [f'EXT-{build.build_id}'])
        report = NodeRun.objects.get(run=run, node_id='report')
        self.assertEqual(report.outputs['status'], ExtensionBuild.Status.DONE)
        self.assertEqual(report.outputs['marks'], 1)
        self.assertEqual(report.outputs['pending'], 1)

    def test_the_ledger_survives_the_move_through_the_engine(self):
        """The workflow path must write exactly the corpus the direct path writes."""
        build = self.make_build()
        self.run_graph(build)

        row = ExtensionVerdict.objects.get(build=build, entry_id='e_1')
        self.assertEqual(row.decision, ExtensionVerdict.Decision.PENDING)
        self.assertEqual(row.ticket_id, f'EXT-{build.build_id}')
        self.assertIsNone(row.human_agreed)
        self.assertIsNone(row.pr_merged)
        self.assertTrue(DevToolsTicket.objects.filter(id=row.ticket_id).exists())

    def test_re_entering_the_node_does_not_spend_a_second_paid_run(self):
        build = self.make_build()
        self.run_graph(build)
        tickets = DevToolsTicket.objects.count()

        run2 = self.run_graph(build)  # e.g. a resume, or a retried task

        self.assertEqual(run2.status, WorkflowRun.Status.AWAITING_APPROVAL)
        self.assertEqual(DevToolsTicket.objects.count(), tickets, 'the arc ran twice')
        node = NodeRun.objects.get(run=run2, node_id='queue')
        self.assertTrue(node.outputs['re_entered'])

    def test_a_build_in_another_project_is_not_reachable(self):
        other = Project.objects.create(
            owner=User.objects.create(username='someone-else'),
            name='theirs',
            github_repo='octo/theirs',
            workspace=self.workspace,
        )
        build = self.make_build()
        ExtensionBuild.objects.filter(pk=build.pk).update(project=other)

        run = self.run_graph(build)

        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        node = NodeRun.objects.get(run=run, node_id='queue')
        self.assertEqual(node.status, NodeRun.Status.FAILED)

    def test_an_infra_failure_fails_the_node_red(self):
        """EVIDENCE_THROUGH_PLAN §4's status rule, seen from the engine: a build that
        cannot mint its envelope is a FAILED node, never a green run with nothing queued."""
        from devtools.extension import stream as extension_stream

        build = self.make_build()
        with mock.patch.object(
            extension_stream, 'mint_envelope', side_effect=RuntimeError('no workstream for you')
        ):
            run = self.run_graph(build)
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertEqual(
            NodeRun.objects.get(run=run, node_id='queue').status, NodeRun.Status.FAILED
        )

    def test_a_blank_build_id_falls_through_to_the_chain_rather_than_failing(self):
        d = self.definition
        nodes = [dict(n) for n in d.nodes]
        nodes[1] = {**nodes[1], 'config': {**nodes[1]['config'], 'cfg': {'build_id': ''}}}
        d.nodes = nodes
        d.save(update_fields=['nodes'])
        build = self.make_build()

        run = self.run_graph(build, definition=d)

        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        self.assertEqual(
            NodeRun.objects.get(run=run, node_id='queue').outputs['build_id'], build.build_id
        )

    def test_the_node_error_type_is_reachable_for_callers(self):
        self.assertTrue(issubclass(ExtensionNodeError, Exception))


class PointerTailIsEditableTests(PointerWorkflowTestCase):
    """The claim this graph shape is justified by: a customer adds a step, we ship no
    code. If this test ever goes red the feature is consistency for its own sake."""

    def test_a_customer_added_step_receives_the_summary_AND_the_pull_request(self):
        d = self.definition
        d.nodes = d.nodes + [
            {
                'id': 'tellteam',
                'type': 'action',
                'config': {
                    'label': 'Tell the team',
                    'cfg': {
                        'integration': 'github',
                        'capability': 'post_comment',
                        'pr_number': '7',
                        'body': '{{ report.summary }} — {{ deliver.pr_url }}',
                        'on_failure': 'continue',
                    },
                },
            }
        ]
        d.edges = d.edges + [{'source': 'deliver', 'target': 'tellteam'}]
        d.customized = True
        d.save(update_fields=['nodes', 'edges', 'customized'])

        build = self.make_build()
        sent = {}

        def _fake_comment(inner_self, ctx):
            sent['body'] = ctx.config.get('body')
            sent['pr_number'] = ctx.config.get('pr_number')
            return {'ok': True}

        with mock.patch.object(run_builder.ActionExec, '_github_comment', _fake_comment):
            run = self.run_graph(build, definition=d)
            # PARKED on the runner. Nothing has been told anybody yet, because there is
            # nothing to tell them.
            self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
            self.assertEqual(sent, {})

            self.deliver(build, pr_url='https://github.com/o/r/pull/7')

        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(sent['pr_number'], '7')
        self.assertIn('Varic queued', sent['body'])
        self.assertIn('https://github.com/o/r/pull/7', sent['body'])
        node = NodeRun.objects.get(run=run, node_id='deliver')
        self.assertEqual(node.outputs['pr_url'], 'https://github.com/o/r/pull/7')

    def test_the_summary_never_claims_a_pr_exists(self):
        build = self.make_build()
        run = self.run_graph(build)
        summary = NodeRun.objects.get(run=run, node_id='report').outputs['summary']
        self.assertNotIn('pull request', summary.lower())
        self.assertNotIn('http', summary.lower())


class PointerFallbackTests(PointerWorkflowTestCase):
    """Deactivating the definition is the rollback, and it has to actually work."""

    def test_no_active_pointer_workflow_means_the_arc_still_runs(self):
        WorkflowDefinition.objects.filter(pk=self.definition.pk).update(is_active=False)
        build = self.make_build()

        with mock.patch('agentbuilder.tasks.run_workflow_task.delay') as fired:
            self.assertEqual(extension_trigger.fire(build), [])
        fired.assert_not_called()

    def test_an_active_pointer_workflow_is_fired_with_the_build(self):
        build = self.make_build()
        with mock.patch('agentbuilder.tasks.run_workflow_task.delay') as fired:
            self.assertEqual(extension_trigger.fire(build), [self.definition.id])
        (_definition_id, payload), _ = fired.call_args
        self.assertEqual(payload['build_id'], build.build_id)
        self.assertEqual(payload['via'], extension_trigger.VIA)
        self.assertEqual(payload['route_path'], '/pricing')

    def test_a_broken_workflow_layer_degrades_to_the_arc_and_never_loses_the_build(self):
        build = self.make_build()
        with mock.patch(
            'agentbuilder.default_workflows.ensure_default_workflows',
            side_effect=RuntimeError('boom'),
        ):
            self.assertEqual(extension_trigger.fire(build), [])

    def test_the_dispatcher_prefers_the_workflow_and_falls_back_when_there_is_none(self):
        from devtools.api import extension_builds as api_extension_builds

        build = self.make_build()
        with mock.patch.object(extension_trigger, 'fire', return_value=[1]) as fire:
            with mock.patch('devtools.extension.tasks.resolve_extension_build.delay') as celery:
                api_extension_builds._dispatch(build.pk)
        fire.assert_called_once()
        celery.assert_not_called()

        with mock.patch.object(extension_trigger, 'fire', return_value=[]):
            with mock.patch('devtools.extension.tasks.resolve_extension_build.delay') as celery:
                api_extension_builds._dispatch(build.pk)
        celery.assert_called_once_with(build.pk)


class PointerHttpEndToEndTests(TestCase):
    """The ONLY tests here that go in through the real HTTP submit.

    `_dispatch` runs inside `transaction.on_commit`, and Django's TestCase wraps each
    test in a transaction that never commits — so on_commit callbacks DO NOT FIRE and a
    test that posts a build proves nothing about what happens after the 202 unless it
    uses `captureOnCommitCallbacks(execute=True)`.
    """

    def setUp(self):
        self.user = User.objects.create(username='designer')
        self.workspace = Workspace.objects.create(name='w', slug='w', created_by=self.user)
        WorkspaceMembership.objects.create(
            workspace=self.workspace, user=self.user, status=WorkspaceMembership.Status.ACTIVE
        )
        self.project = Project.objects.create(
            owner=self.user, name='p', github_repo='octo/hello', workspace=self.workspace
        )
        give_github(self.project, 'ghp_x')
        ProjectSiteOrigin.objects.create(
            project=self.project, origin=INGEST_ORIGIN, created_by=self.user
        )
        _row, self.token = ExtensionToken.mint(self.user, 'Work Chrome')

    def _post(self):
        return self.client.post(
            BUILDS_URL,
            data=json.dumps(ingest_packet()),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )

    def test_a_real_submit_reaches_the_pointer_workflow(self):
        with mock.patch('agentbuilder.tasks.run_workflow_task.delay') as fired:
            with mock.patch('devtools.extension.tasks.resolve_extension_build.delay') as celery:
                with self.captureOnCommitCallbacks(execute=True):
                    resp = self._post()

        self.assertEqual(resp.status_code, 202)
        fired.assert_called_once()
        definition_id, payload = fired.call_args[0]
        self.assertEqual(
            definition_id,
            WorkflowDefinition.objects.get(project=self.project, seed_key=POINTER_KEY).id,
        )
        self.assertEqual(payload['via'], extension_trigger.VIA)
        self.assertEqual(payload['build_id'], ExtensionBuild.objects.get().build_id)
        # The arc's own task must NOT also run — that would queue the packet twice.
        celery.assert_not_called()

    def test_a_real_submit_still_builds_when_the_workflow_is_off(self):
        ensure_default_workflows(self.project)
        WorkflowDefinition.objects.filter(project=self.project, seed_key=POINTER_KEY).update(
            is_active=False
        )

        with mock.patch('agentbuilder.tasks.run_workflow_task.delay') as fired:
            with mock.patch('devtools.extension.tasks.resolve_extension_build.delay') as celery:
                with self.captureOnCommitCallbacks(execute=True):
                    resp = self._post()

        self.assertEqual(resp.status_code, 202)
        fired.assert_not_called()
        celery.assert_called_once_with(ExtensionBuild.objects.get().pk)
