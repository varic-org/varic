"""T7: launch_run consumes notes + delivery; T1: last-run summary + runs filter.

Unit-level: exercises LaunchRunExec's notes threading and delivery override (mode +
base branch → dedicated RunSession lane + callback provenance), and the api helpers
that back the listing observability (last_run summary, runs filter).
"""

from django.contrib.auth import get_user_model
from django.test import TestCase

from devtools.models import DevToolsTicket, Project, RunSession

from ..api_workflow import _last_run_summary, _run_row
from ..models import NodeRun, WorkflowDefinition, WorkflowRun, WorkflowRunCallback
from ..run_builder import _parse_delivery, run_definition


class _Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(
            harness_id='claude', name='varic', owner=self.user, github_repo='o/r'
        )

    def _park(self, cfg):
        d = WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {}},
                {'id': 'launch', 'type': 'launch_run', 'config': {'cfg': cfg}},
            ],
            edges=[{'source': 'start', 'target': 'launch'}],
        )
        return run_definition(d, owner=self.user, project=self.project)


class ParseDeliveryTests(TestCase):
    def test_defaults_to_pr_into_default(self):
        self.assertEqual(_parse_delivery(None), ('pr', ''))
        self.assertEqual(_parse_delivery({}), ('pr', ''))
        self.assertEqual(_parse_delivery('garbage'), ('pr', ''))
        self.assertEqual(_parse_delivery({'mode': 'weird'}), ('pr', ''))

    def test_reads_mode_and_base(self):
        self.assertEqual(
            _parse_delivery({'mode': 'branch', 'base_branch': ' dev '}), ('branch', 'dev')
        )
        self.assertEqual(
            _parse_delivery('{"mode":"pr","base_branch":"release"}'), ('pr', 'release')
        )


class LaunchNotesTests(_Base):
    def test_notes_appended_to_objective(self):
        wf_run = self._park({'objective': 'Fix login', 'notes': 'Keep the API stable.'})
        ticket = DevToolsTicket.objects.get(id=f'WF-{wf_run.id}-1')
        self.assertIn('Fix login', ticket.what_to_do)
        self.assertIn('Notes:', ticket.what_to_do)
        self.assertIn('Keep the API stable.', ticket.what_to_do)

    def test_no_notes_leaves_objective_clean(self):
        wf_run = self._park({'objective': 'Fix login'})
        ticket = DevToolsTicket.objects.get(id=f'WF-{wf_run.id}-1')
        self.assertEqual(ticket.what_to_do, 'Fix login')
        self.assertNotIn('Notes:', ticket.what_to_do)


class LaunchDeliveryTests(_Base):
    def test_pr_default_no_session_no_override(self):
        wf_run = self._park({'objective': 'x'})
        ticket = DevToolsTicket.objects.get(id=f'WF-{wf_run.id}-1')
        self.assertIsNone(ticket.stream)  # General lane
        cb = WorkflowRunCallback.objects.get(workflow_run=wf_run)
        self.assertEqual(cb.delivery_mode, 'pr')
        self.assertEqual(cb.delivery_base_branch, '')

    def test_branch_mode_records_override(self):
        wf_run = self._park(
            {'objective': 'x', 'delivery': {'mode': 'branch', 'base_branch': 'dev'}}
        )
        ticket = DevToolsTicket.objects.get(id=f'WF-{wf_run.id}-1')
        self.assertIsNotNone(ticket.stream)
        session = ticket.stream
        # base_branch is the cleanly-named WORK branch; the chosen base rides delivery_base_branch.
        self.assertEqual(session.base_branch, f'runner/feat/x-wf{wf_run.id}-1')
        self.assertEqual(session.delivery_base_branch, 'dev')
        self.assertEqual(session.delivery_mode, 'branch')
        self.assertEqual(session.status, RunSession.Status.ACTIVE)
        self.assertTrue(session.auto_close)
        cb = WorkflowRunCallback.objects.get(workflow_run=wf_run)
        self.assertEqual(cb.delivery_mode, 'branch')
        self.assertEqual(cb.delivery_base_branch, 'dev')

    def test_pr_into_non_default_base_creates_lane(self):
        wf_run = self._park(
            {'objective': 'x', 'delivery': {'mode': 'pr', 'base_branch': 'release'}}
        )
        ticket = DevToolsTicket.objects.get(id=f'WF-{wf_run.id}-1')
        self.assertIsNotNone(ticket.stream)
        self.assertEqual(
            ticket.stream.base_branch, f'runner/feat/x-wf{wf_run.id}-1'
        )  # clean work branch
        self.assertEqual(ticket.stream.delivery_base_branch, 'release')  # fork/PR base
        cb = WorkflowRunCallback.objects.get(workflow_run=wf_run)
        self.assertEqual(cb.delivery_mode, 'pr')
        self.assertEqual(cb.delivery_base_branch, 'release')


class LastRunSummaryTests(_Base):
    def _run(self, status, **kw):
        return WorkflowRun.objects.create(
            owner=self.user, project=self.project, status=status, **kw
        )

    def test_done_uses_pr_url_from_launch_node(self):
        run = self._run(WorkflowRun.Status.DONE)
        NodeRun.objects.create(
            run=run,
            node_id='launch',
            node_type='launch_run',
            status=NodeRun.Status.DONE,
            outputs={'pr_url': 'https://gh/pr/1'},
        )
        s = _last_run_summary(run)
        self.assertEqual(s['status'], 'done')
        self.assertEqual(s['summary'], 'https://gh/pr/1')

    def test_done_without_pr_url_says_done(self):
        run = self._run(WorkflowRun.Status.DONE)
        NodeRun.objects.create(run=run, node_id='n', node_type='llm', status=NodeRun.Status.DONE)
        self.assertEqual(_last_run_summary(run)['summary'], 'done')

    def test_awaiting_uses_ticket_id_from_proposal(self):
        run = self._run(WorkflowRun.Status.AWAITING_APPROVAL)
        NodeRun.objects.create(
            run=run,
            node_id='launch',
            node_type='launch_run',
            status=NodeRun.Status.AWAITING_APPROVAL,
            outputs={'proposals': [{'params': {'ticket_id': 'WF-9-1'}}]},
        )
        self.assertEqual(_last_run_summary(run)['summary'], 'WF-9-1')

    def test_failed_uses_error(self):
        run = self._run(WorkflowRun.Status.FAILED, error='boom happened')
        self.assertEqual(_last_run_summary(run)['summary'], 'boom happened')

    def test_run_row_has_timestamps(self):
        run = self._run(WorkflowRun.Status.DONE)
        row = _run_row(run)
        self.assertIn('started_at', row)
        self.assertIn('completed_at', row)

    def _handled_run(self):
        run = self._run('handled')
        NodeRun.objects.create(
            run=run, node_id='start', node_type='trigger', status=NodeRun.Status.DONE
        )
        NodeRun.objects.create(
            run=run,
            node_id='launch',
            node_type='launch_run',
            status=NodeRun.Status.FAILED,
            error='coding run failed — ticket WF-9-1 blocked',
            outputs={
                'ticket_id': 'WF-9-1',
                'error': {
                    'kind': 'agent',
                    'message': 'coding run failed — ticket WF-9-1 blocked',
                    'node': 'launch',
                    'ticket_id': 'WF-9-1',
                },
                'branch': 'failure',
            },
        )
        NodeRun.objects.create(
            run=run, node_id='onfail', node_type='propose', status=NodeRun.Status.DONE
        )
        return run

    def test_handled_summary_and_tallies(self):
        s = _last_run_summary(self._handled_run())
        self.assertEqual(s['status'], 'handled')
        self.assertEqual(s['summary'], 'coding node failed — handled')
        self.assertEqual(s['ok_count'], 2)
        self.assertEqual(s['failed_count'], 1)
        self.assertEqual(s['reason'], 'launch · WF-9-1: coding run failed — ticket WF-9-1 blocked')

    def test_handled_summary_generic_node(self):
        run = self._run('handled')
        NodeRun.objects.create(
            run=run,
            node_id='q1',
            node_type='query',
            status=NodeRun.Status.FAILED,
            error='bad sql',
            outputs={
                'error': {'kind': 'infra', 'message': 'bad sql', 'node': 'q1', 'ticket_id': ''},
                'branch': 'failure',
            },
        )
        s = _last_run_summary(run)
        self.assertEqual(s['summary'], 'q1 failed — handled')
        self.assertEqual(s['reason'], 'q1: bad sql')

    def test_run_row_tallies_and_reason(self):
        row = _run_row(self._handled_run())
        self.assertEqual(row['status'], 'handled')
        self.assertEqual(row['ok_count'], 2)
        self.assertEqual(row['failed_count'], 1)
        self.assertEqual(row['node_run_count'], 3)
        self.assertEqual(
            row['reason'], 'launch · WF-9-1: coding run failed — ticket WF-9-1 blocked'
        )

    def test_run_row_clean_run_has_empty_reason(self):
        run = self._run(WorkflowRun.Status.DONE)
        NodeRun.objects.create(run=run, node_id='n', node_type='llm', status=NodeRun.Status.DONE)
        row = _run_row(run)
        self.assertEqual(row['reason'], '')
        self.assertEqual(row['ok_count'], 1)
        self.assertEqual(row['failed_count'], 0)
