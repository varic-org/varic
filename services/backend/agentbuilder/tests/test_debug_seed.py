"""The "Debug a report" default: what must stay true of the graph itself.

The claims here are the ones a future edit would break silently. Chiefly: NOTHING IN THIS
GRAPH WRITES CODE BEFORE A HUMAN APPROVES. That is one gate node today, and a single new
edge from `investigate` to `debugfix` would remove the guarantee while every other test
stayed green — so it is asserted as a property of every path, not as the presence of a node.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_debug_seed
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from .. import debug_reply
from ..debug_seed import _DEBUG_EDGES, _DEBUG_NODES, DEBUG_LANE_KEY
from ..default_workflows import _nodes_for_seed, ensure_default_workflows
from ..fixtures import project_for
from ..models import Connection, NodeRun, WorkflowDefinition, WorkflowRun
from ..run_builder import _AGENT_REVIEW_DEFAULT
from .test_agent_tools import _FakeAnthropic, _reply, _text


def _node(node_id):
    return next(n for n in _DEBUG_NODES if n['id'] == node_id)


def _paths(source, target, seen=()):
    """Every path from `source` to `target` as a list of node ids."""
    if source == target:
        return [[source]]
    if source in seen:
        return []
    out = []
    for e in _DEBUG_EDGES:
        if e['source'] == source:
            for rest in _paths(e['target'], target, (*seen, source)):
                out.append([source, *rest])
    return out


class DebugGraphShapeTests(SimpleTestCase):
    def test_the_four_steps_are_the_four_steps(self):
        self.assertEqual(
            [n['id'] for n in _DEBUG_NODES],
            ['incident', 'investigate', 'debuggate', 'debugfix'],
        )
        self.assertEqual(
            [n['type'] for n in _DEBUG_NODES],
            ['trigger', 'agent', 'gate', 'launch_run'],
        )

    def test_nothing_reaches_the_coding_run_without_passing_the_gate(self):
        """The whole release's promise, as a property of the graph rather than a node.

        Every route from the diagnosis to the thing that writes code must pass through the
        human gate. A future edge that bypasses it fails HERE."""
        routes = _paths('investigate', 'debugfix')
        self.assertTrue(routes, 'the fix step is unreachable — the graph is broken')
        for r in routes:
            self.assertIn('debuggate', r, f'{" → ".join(r)} reaches the coding run ungated')

    def test_the_gate_requires_approval_and_shows_the_diagnosis(self):
        cfg = _node('debuggate')['config']['cfg']
        self.assertEqual(cfg['require_approval'], 'true')
        self.assertIn('{{ investigate.output }}', cfg['input'])

    def test_the_diagnosis_goes_straight_to_the_gate(self):
        routes = {tuple(r) for r in _paths('investigate', 'debuggate')}
        self.assertEqual(routes, {('investigate', 'debuggate')})

    def test_no_edge_claims_a_branch_the_executor_never_emits(self):
        """`failure` is real (`on_failure: continue` writes it). `declined` is not."""
        for e in _DEBUG_EDGES:
            if 'branch' in e:
                self.assertEqual(
                    e['branch'],
                    'failure',
                    f'{e["source"]}→{e["target"]} labels an edge '
                    f'"{e["branch"]}", which no node in this graph ever emits',
                )

    def test_every_soft_failing_step_declares_its_survivable_route_TWICE(self):
        """`on_failure: 'continue'` alone continues nothing.

        When a node emits a branch, an unlabelled edge out of it is NOT followed — the
        executor states this on the skipped node itself. So a step marked continue-on-
        failure needs its onward edge declared a second time with `branch: 'failure'`, or
        its failure silently skips everything after it."""
        soft = {
            n['id']
            for n in _DEBUG_NODES
            if (n['config'].get('cfg') or {}).get('on_failure') == 'continue'
        }
        self.assertTrue(soft, 'no soft-failing step — this test is now vacuous')
        for nid in soft:
            # A GATE IS THE ONE DELIBERATE EXCEPTION, and it is the opposite failure. The
            # only step after an approval gate is the thing it gates, so a failure edge out
            # of it would be a route AROUND the approval — the coding run reached because
            # the gate broke. `debuggate` continues with no failure edge: the run settles
            # `handled` and stops.
            if _node(nid)['type'] == 'gate':
                self.assertEqual(
                    [
                        e
                        for e in _DEBUG_EDGES
                        if e['source'] == nid and e.get('branch') == 'failure'
                    ],
                    [],
                    f'{nid} is a gate: a failure edge out of it routes around the approval',
                )
                continue
            targets = [e['target'] for e in _DEBUG_EDGES if e['source'] == nid]
            for t in set(targets):
                labels = {
                    e.get('branch') for e in _DEBUG_EDGES if e['source'] == nid and e['target'] == t
                }
                self.assertEqual(
                    labels,
                    {None, 'failure'},
                    f'{nid}→{t} is declared {sorted(str(x) for x in labels)}. A step that '
                    f'continues on failure must declare its onward edge plain AND on '
                    f'`failure`, or a failure there skips everything downstream in silence.',
                )

    def test_investigate_reads_code_and_the_projects_sources(self):
        """Both CATALOG tools, in catalog order; the project's sources arrive through the
        switch, on by default for every seeded agent step (OWNED_MCP_CLIENT_PLAN D3).
        `list_files` rides with `read_file` everywhere (R345): a step that can open a path
        and cannot find one guesses."""
        cfg = _node('investigate')['config']['cfg']
        self.assertEqual(cfg['tools'], '["read_file","list_files"]')
        self.assertEqual(cfg['use_project_sources'], 'true')

    def test_investigate_names_the_STRONGER_model_by_naming_none(self):
        """No model string in the template: materialization fills the best tier. A pinned
        cheaper one would quietly cheapen a diagnosis a human is about to act on."""
        self.assertNotIn('model', _node('investigate')['config']['cfg'])
        seeded = _nodes_for_seed(_DEBUG_NODES)
        model = next(n for n in seeded if n['id'] == 'investigate')['config']['cfg']['model']
        self.assertEqual(model, _AGENT_REVIEW_DEFAULT)

    def test_the_coding_run_fails_loudly(self):
        """Nothing follows the coding run, so a run that cannot start is a failed run, not
        a handled one."""
        self.assertNotIn('on_failure', _node('debugfix')['config']['cfg'])
        self.assertEqual([e for e in _DEBUG_EDGES if e['source'] == 'debugfix'], [])

    def test_the_report_is_composed_from_the_fields(self):
        composed = debug_reply.with_report(
            {'diagnosis': 'the key outgrew its column', 'confidence': 'confirmed'}
        )
        self.assertIn('the key outgrew its column', composed['report'])

    def test_the_trigger_is_not_called_start(self):
        """Every other seed's trigger is `start`. A distinct id keeps a trigger-binding
        rewrite visible."""
        self.assertEqual(_DEBUG_NODES[0]['id'], 'incident')


class DebugDefaultMaterializesTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')

    def test_it_materializes_as_a_non_deletable_default(self):
        ensure_default_workflows(self.project)
        d = WorkflowDefinition.objects.get(project=self.project, seed_key=DEBUG_LANE_KEY)
        self.assertEqual(d.name, 'Debug a report')
        self.assertEqual(len(d.nodes), 4)
        self.assertEqual(len(d.edges), len(_DEBUG_EDGES))

    def test_materializing_twice_does_not_duplicate_it(self):
        ensure_default_workflows(self.project)
        ensure_default_workflows(self.project)
        self.assertEqual(
            WorkflowDefinition.objects.filter(
                project=self.project, seed_key=DEBUG_LANE_KEY
            ).count(),
            1,
        )


class DebugRunReachesTheGateTests(TestCase):
    """The REAL executor over the REAL seeded definition through the REAL run endpoint,
    with only the model faked: it reaches the human gate and stops there.
    """

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')
        Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='anthropic',
            name='a',
            secret_config={'api_key': 'x'},
        )
        ensure_default_workflows(self.project)
        self.definition = WorkflowDefinition.objects.get(
            project=self.project, seed_key=DEBUG_LANE_KEY
        )
        self.client.force_login(self.user)

    #: A reply that HONOURS THE OUTPUT CONTRACT. The investigate step carries the
    #: `Postmortem` skill, which declares six fields — so a plain sentence is a shape miss
    #: and the step fails after its one retry. That is the contract working, and it is why
    #: the fixture is a JSON object rather than prose. `headline` is the sixth, and its
    #: arrival broke this fixture, which is the drift guard doing its job: a required field
    #: the model is not told about is a field it will not send.
    DIAGNOSIS = (
        '{"headline": "checkout 500s: an empty basket reaches compute_total", '
        '"diagnosis": "cart.py:88 indexes items[0] on an empty basket", '
        '"confidence": "confirmed", '
        '"evidence": ["POST /checkout 500s from 14:02", "deploy abc123 touched cart.py"], '
        '"suspected_files": ["cart.py:88"], '
        '"not_reached": []}'
    )

    def _run(self):
        fake = _FakeAnthropic([_reply([_text(self.DIAGNOSIS)])])
        with patch('anthropic.Anthropic', return_value=fake):
            resp = self.client.post(
                f'/api/agent/workflow/definitions/{self.definition.id}/run/',
                data='{}',
                content_type='application/json',
            )
        self.assertEqual(resp.status_code, 200)
        run = WorkflowRun.objects.get(id=resp.json()['id'])
        return run, {nr.node_id: nr for nr in run.node_runs.all()}

    def test_a_hand_run_gets_past_the_trigger_and_investigates(self):
        """The exact regression: no step may bind a payload field the trigger did not
        publish. Asserted on the node, and on the run's own error being empty."""
        run, by_id = self._run()
        self.assertEqual(run.error or '', '', f'the run failed: {run.error}')
        self.assertEqual(by_id['investigate'].status, NodeRun.Status.DONE)
        # `report`, `detail` and `headline` are added by the engine, not declared by the
        # skill: the plain half and the engineering half.
        out = by_id['investigate'].outputs or {}
        self.assertIn('• cart.py:88', out['detail'])
        self.assertNotIn('• cart.py:88', out['report'])
        self.assertNotIn('[]', out['report'])
        self.assertNotIn('[]', out['detail'])
        self.assertEqual(
            out.get('headline'), 'checkout 500s: an empty basket reaches compute_total'
        )
        out = by_id['investigate'].outputs
        self.assertIn('cart.py:88', str(out))
        # the declared fields sit at the top level so the gate and the fix step can bind
        # them by name, and `output` carries the diagnosis text
        self.assertEqual(out['suspected_files'], ['cart.py:88'])
        self.assertIn('cart.py:88', out['output'])

    def test_it_parks_at_the_gate_and_writes_nothing(self):
        """The release's promise, on a real run rather than on the graph: the coding step
        must not have been reached at all while a human has not answered."""
        run, by_id = self._run()
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        self.assertEqual(by_id['debuggate'].status, NodeRun.Status.AWAITING_APPROVAL)
        self.assertNotIn(
            'debugfix', by_id, 'the coding run was reached before anyone approved anything'
        )
