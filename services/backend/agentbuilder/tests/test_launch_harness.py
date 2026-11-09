"""Node-owned harness on launch_run: cfg `harness` (a DevToolsHarness id) rides a
dedicated RunSession lane — even when delivery is the project default — so the
claim resolves it over the project harness. Unknown/foreign ids fail the run
honestly BEFORE any ticket exists. Mirrors test_launch_delivery.py (R11 pattern).
"""

from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase

from devtools.models import DevToolsHarness, DevToolsTicket, Project, RunSession

from ..models import WorkflowDefinition, WorkflowRun
from ..run_builder import run_definition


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

    def _custom(self, owner):
        return DevToolsHarness.objects.create(
            id=uuid4().hex,
            owner=owner,
            name='Custom',
            worker_model='claude-haiku-4-5-20251001',
            review_model='claude-sonnet-4-6',
        )


class LaunchHarnessTests(_Base):
    def test_harness_cfg_creates_lane_with_harness(self):
        # Default delivery would normally stay in the General lane — a pinned harness
        # forces the dedicated session, because the claim reads harness off the session.
        # `gemini`, not `fast`: migration 0084 DELETED the tier builtins (Fast/Balanced/
        # Quality) and this test kept pinning one, so the node failed with "unknown
        # harness" and the run came back FAILED instead of parking.
        wf_run = self._park({'objective': 'x', 'harness': 'gemini'})
        self.assertEqual(wf_run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        ticket = DevToolsTicket.objects.get(id=f'WF-{wf_run.id}-1')
        self.assertIsNotNone(ticket.stream)
        self.assertEqual(ticket.stream.harness_id, 'gemini')
        self.assertEqual(ticket.stream.base_branch, f'runner/feat/x-wf{wf_run.id}-1')
        self.assertEqual(ticket.stream.delivery_mode, 'pr')  # project default preserved
        self.assertEqual(ticket.stream.status, RunSession.Status.ACTIVE)

    def test_no_harness_cfg_stays_general(self):
        wf_run = self._park({'objective': 'x'})
        ticket = DevToolsTicket.objects.get(id=f'WF-{wf_run.id}-1')
        self.assertIsNone(ticket.stream)  # General lane — zero regression

    def test_harness_rides_with_delivery_override(self):
        wf_run = self._park(
            {
                'objective': 'x',
                'harness': 'codex',  # a LISTED builtin; 'quality' was dropped by 0084
                'delivery': {'mode': 'branch', 'base_branch': 'dev'},
            }
        )
        ticket = DevToolsTicket.objects.get(id=f'WF-{wf_run.id}-1')
        session = ticket.stream
        self.assertEqual(session.harness_id, 'codex')
        self.assertEqual(session.delivery_mode, 'branch')
        self.assertEqual(session.delivery_base_branch, 'dev')

    def test_own_custom_harness_allowed(self):
        h = self._custom(self.user)
        wf_run = self._park({'objective': 'x', 'harness': h.id})
        ticket = DevToolsTicket.objects.get(id=f'WF-{wf_run.id}-1')
        self.assertEqual(ticket.stream.harness_id, h.id)

    def test_unknown_harness_fails_honestly(self):
        wf_run = self._park({'objective': 'x', 'harness': 'nope'})
        self.assertEqual(wf_run.status, WorkflowRun.Status.FAILED)
        self.assertIn('nope', wf_run.error)
        self.assertEqual(DevToolsTicket.objects.count(), 0)  # failed BEFORE side effects
        self.assertEqual(RunSession.objects.count(), 0)

    def test_other_users_harness_rejected(self):
        other = get_user_model().objects.create_user(username='other', password='pw')
        h = self._custom(other)
        wf_run = self._park({'objective': 'x', 'harness': h.id})
        self.assertEqual(wf_run.status, WorkflowRun.Status.FAILED)
        self.assertIn(h.id, wf_run.error)
        self.assertEqual(DevToolsTicket.objects.count(), 0)

    def test_seed_fix_node_pins_quick_fix_harness(self):
        from ..management.commands.seed_fix_demo import _NODES

        fix = next(n for n in _NODES if n['id'] == 'fix')
        self.assertEqual(fix['config']['cfg'].get('harness'), 'quick_fix')

    def test_quick_fix_harness_resolves_as_valid_node_harness(self):
        # The built-in seeded by migration 0075 is a valid node harness id: pinning it
        # creates the dedicated lane and the claim resolves the Quick Fix recipe (lean
        # crew, no premap/arch-review, sonnet worker+review).
        wf_run = self._park({'objective': 'x', 'harness': 'quick_fix'})
        self.assertEqual(wf_run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        ticket = DevToolsTicket.objects.get(id=f'WF-{wf_run.id}-1')
        self.assertEqual(ticket.stream.harness_id, 'quick_fix')

        from devtools.api import _harness_config

        cfg = _harness_config(self.project, override=ticket.stream.harness)
        self.assertEqual(cfg['name'], 'Quick Fix')
        self.assertEqual(cfg['worker_model'], 'claude-sonnet-4-6')
        self.assertEqual(cfg['review_model'], 'claude-sonnet-4-6')
        self.assertFalse(cfg['premap_enabled'])
        self.assertFalse(cfg['arch_review_enabled'])
