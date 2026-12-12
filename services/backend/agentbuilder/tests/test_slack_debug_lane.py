"""The Slack `debug` lane, retargeted: what must stay true once it stops dead-ending.

Before this, `clarify`, `question` and `debug` shared ONE edge into a single `respond`
agent whose own brief told it *"You cannot see the code itself"*. The lane classified
correctly and then answered from the thread alone — the most expensive kind of wrong,
because the run went green and the reply read like an answer.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_slack_debug_lane
"""

import json

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from .. import debug_reply, debug_seed, slack_seed
from ..default_workflows import SLACK_MENTION_KEY, ensure_default_workflows
from ..fixtures import project_for
from ..models import WorkflowDefinition

_NODES = slack_seed._SLACK_NODES
_EDGES = slack_seed._SLACK_EDGES

# THE IDS ARE THE STAMP'S OUTPUT, not hand-chosen: `ackdebug` is parent-owned, and the
# five after it are the standalone default's own ids under the prefix
# `stampSteps.prefixFor('Debug a report')` derives — `dar_`. That is what makes the seed the
# transform's RECORDED OUTPUT rather than a second hand-written copy of it.
_DEBUG_LANE = (
    'ackdebug',
    'dar_investigate',
    'dar_diagreply',
    'dar_debuggate',
    'dar_debugfix',
    'dar_debugreply',
)
_PREFIX = 'dar_'


def _node(node_id):
    return next(n for n in _NODES if n['id'] == node_id)


def _paths(source, target, seen=()):
    if source == target:
        return [[source]]
    if source in seen:
        return []
    out = []
    for e in _EDGES:
        if e['source'] == source:
            for rest in _paths(e['target'], target, (*seen, source)):
                out.append([source, *rest])
    return out


class TheDebugLaneNoLongerDeadEndsTests(SimpleTestCase):
    def test_the_debug_branch_does_not_reach_the_answerer_at_all(self):
        """Not "also goes somewhere else" — it must not land on `respond` any more. Two
        steps claiming the same job is how the lane looked correct while doing nothing."""
        debug_edges = [e for e in _EDGES if e.get('branch') == 'debug']
        self.assertEqual([e['target'] for e in debug_edges], ['ackdebug'])
        self.assertNotIn(
            'respond',
            {n for r in _paths('ackdebug', 'dar_debugreply') for n in r},
            'the debug lane still routes through the thread-only answerer',
        )

    def test_the_answerer_no_longer_claims_it_can_diagnose(self):
        """The sentence had to come OUT, not just be routed around. Left in, a `clarify`
        or `question` reply would still volunteer a diagnosis from the thread — which is
        the exact behaviour the new lane exists to replace."""
        brief = slack_seed._RESPOND_INSTRUCTIONS
        for phrase in ('debugging question', 'best diagnosis'):
            self.assertNotIn(phrase, brief, f'{phrase!r} is still in the answerer brief')
        # and it says the true thing about itself: it reads the repo and asks the
        # project's sources — no hedge about "when `read_file` is among your tools", because
        # it always is now — and it does not claim to have looked at what it could not reach
        self.assertNotIn('cannot see the code', brief)
        self.assertNotIn('among your tools', brief)
        self.assertIn("project's connected sources", brief)
        self.assertIn('not checked', brief)

    def test_the_five_lanes_are_still_the_five_lanes(self):
        """The classifier is untouched. `clarify` stays FIRST because the classifier's
        low-confidence fallback is `options[0]` — ask, do not spend."""
        options = json.loads(_node('classify')['config']['cfg']['options'])
        self.assertEqual(options, ['clarify', 'question', 'debug', 'fix', 'build'])

    def test_nothing_in_the_debug_lane_reaches_the_coding_run_ungated(self):
        routes = _paths('dar_investigate', 'dar_debugfix')
        self.assertTrue(routes, 'the debug lane cannot reach its coding run at all')
        for r in routes:
            self.assertIn('dar_debuggate', r, f'{" → ".join(r)} writes code ungated')

    def test_the_diagnosis_is_posted_before_the_gate(self):
        routes = {tuple(r) for r in _paths('dar_investigate', 'dar_debuggate')}
        self.assertEqual(routes, {('dar_investigate', 'dar_diagreply', 'dar_debuggate')})

    def test_every_soft_failing_step_in_THIS_graph_declares_its_route_twice(self):
        """Whole-graph, not just the new lane — which is how the pre-existing hole in the
        FIX lane surfaced. `ackfix` is continue-on-failure and its onward edge was
        declared once, so an ack that could not post skipped summarize, the gate, the
        coding run and the reply, and the run called itself `handled`.

        It matters most on the newest one: `ack` sits ahead of the classifier, on the only
        edge every lane passes through, so a single undeclared failure edge there would
        take all five down in silence.

        When a node emits a branch, an unlabelled edge out of it is NOT followed."""
        soft = {
            n['id']
            for n in _NODES
            if (n['config'].get('cfg') or {}).get('on_failure') == 'continue'
        }
        self.assertIn('ackfix', soft, 'the fix lane no longer acks — update this test')
        self.assertIn('ack', soft, 'the mention is no longer acknowledged — update this test')
        for nid in soft:
            # A GATE IS THE ONE DELIBERATE EXCEPTION, and it is the opposite failure. The
            # only step after an approval gate is the thing it gates, so giving its failure
            # an onward edge would be a way AROUND the approval — the run would reach the
            # coding step because the gate broke. `dar_debuggate` therefore continues with
            # no failure edge at all: the run settles `handled` and stops, and the thread
            # already has its diagnosis because `dar_diagreply` runs before the gate.
            if _node(nid)['type'] == 'gate':
                self.assertEqual(
                    [e for e in _EDGES if e['source'] == nid and e.get('branch') == 'failure'],
                    [],
                    f'{nid} is a gate: a failure edge out of it routes around the approval',
                )
                continue
            for t in {e['target'] for e in _EDGES if e['source'] == nid}:
                labels = {
                    e.get('branch') for e in _EDGES if e['source'] == nid and e['target'] == t
                }
                self.assertEqual(
                    labels,
                    {None, 'failure'},
                    f'{nid}→{t} is declared {sorted(str(x) for x in labels)}. A step that '
                    'continues on failure must declare its onward edge plain AND on '
                    '`failure`, or its failure skips everything downstream in silence.',
                )

    def test_the_lane_carries_the_standalone_defaults_OWN_instructions(self):
        """The same OBJECT, not a paraphrase — the stamp is a copy, so a reworded brief
        here would make it a behaviour change.

        The objective is deliberately NOT shared: it contains a binding, and rewriting that
        binding to name the prefixed copy is exactly what the stamp does, so the shared
        object would have to be the un-rewritten one and this step would bind a node id
        that does not exist here. Its relationship to the default's is pinned by
        `test_the_lanes_bindings_are_the_defaults_with_the_trigger_REMAPPED` instead."""
        self.assertIs(slack_seed._DEBUG_INSTRUCTIONS, debug_seed._INVESTIGATE_INSTRUCTIONS)

    def test_investigate_binds_the_WHOLE_trigger_and_not_a_field(self):
        """A field binding is a bet on which trigger fired; unbound would auto-bind to
        `ackdebug`, whose output is a reply receipt rather than the thread."""
        self.assertEqual(_node('dar_investigate')['config']['cfg']['input'], '{{ start }}')

    def test_the_ids_are_the_prefixed_child_ids(self):
        """Not hand-chosen names that merely look similar. If these drift from what
        `stampSteps` produces, the seed stops being the transform's recorded output and the
        two become two hand-written copies again — which is the thing PR-7 exists to end."""
        from ..debug_seed import _DEBUG_NODES

        expected = ['ackdebug'] + [
            f'{_PREFIX}{n["id"]}' for n in _DEBUG_NODES if n['type'] != 'trigger'
        ]
        self.assertEqual(list(_DEBUG_LANE), expected)

    def test_the_debug_lane_gets_its_own_reply_steps(self):
        """`fixreply` belongs to the fix lane and is bound to it. Sharing it would make
        one node answer to two lanes with two different bodies."""
        for nid in ('dar_diagreply', 'dar_debugreply'):
            self.assertIn(nid, {n['id'] for n in _NODES})
        self.assertNotIn('fixreply', {n for r in _paths('ackdebug', 'dar_debugreply') for n in r})

    def test_both_replies_are_the_READABLE_ones(self):
        """The lane posts into a real channel, so it is the surface where the old spliced
        body was actually read — the diagnosis paragraph, then the characters `[]`, then
        the whole paragraph AGAIN above the pull-request link.

        Both replies now carry NO `body` at all. The composed report still arrives, because
        `_slack_body` reads it off the step above; what is gone is the hardcoded `{{ }}`,
        which resolved before the node ran and so turned a step that could not produce a
        `report` into a reply that never posted (uat, 2026-09-14). This asserts the OUTPUT
        rather than the binding — which is what the old version should have done, since a
        binding string proves only that somebody typed it."""
        from ..helpers import _slack_body

        cfg = _node('dar_diagreply')['config']['cfg']
        self.assertNotIn('body', cfg)
        # …and the engineering half is still offered rather than posted
        self.assertEqual(cfg['details_field'], 'detail')
        composed = debug_reply.with_report({'diagnosis': 'the key outgrew its column'})
        self.assertEqual(_slack_body(composed), composed['report'])

        self.assertNotIn('body', _node('dar_debugreply')['config']['cfg'])
        after = _slack_body({'pr_url': 'https://github.com/o/r/pull/7'})
        self.assertIn('https://github.com/o/r/pull/7', after)
        self.assertNotIn('the key outgrew its column', after, 'it says the diagnosis again')
        self.assertLess(len(after), 100)

    def test_investigate_reads_code_and_the_projects_sources(self):
        """Both CATALOG tools, in catalog order; the project's sources arrive through the
        switch, on by default for every seeded agent step (OWNED_MCP_CLIENT_PLAN D3).
        `list_files` rides with `read_file` everywhere (R345) — a step that can open a path
        and cannot find one guesses, which is what it did on checkout-sim."""
        cfg = _node('dar_investigate')['config']['cfg']
        self.assertEqual(cfg['tools'], '["read_file","list_files"]')
        self.assertEqual(cfg['use_project_sources'], 'true')


class TheRetargetedLaneMaterializesTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')

    def test_the_slack_default_ships_the_lane(self):
        ensure_default_workflows(self.project, include_deprecated=True)
        d = WorkflowDefinition.objects.get(project=self.project, seed_key=SLACK_MENTION_KEY)
        ids = {n['id'] for n in d.nodes}
        for nid in _DEBUG_LANE:
            self.assertIn(nid, ids)
        self.assertNotIn(
            {'source': 'classify', 'target': 'respond', 'branch': 'debug'},
            d.edges,
            'the materialized graph still routes debug into the answerer',
        )

    def test_the_lanes_investigate_step_names_the_stronger_model(self):
        """It names no model, so materialization fills the best tier — same as the
        standalone default, and unlike the two cheap answer steps beside it."""
        ensure_default_workflows(self.project, include_deprecated=True)
        d = WorkflowDefinition.objects.get(project=self.project, seed_key=SLACK_MENTION_KEY)
        by_id = {n['id']: n for n in d.nodes}
        strong = by_id['dar_investigate']['config']['cfg']['model']
        self.assertTrue(strong)
        self.assertNotEqual(strong, by_id['respond']['config']['cfg']['model'])


class TheSlackLaneIS_TheStandaloneDefaultsStepsTests(SimpleTestCase):
    """G5, as much of it as is TRUE — and the gap said out loud rather than papered over.

    The plan asks for the Slack lane to be "produced by the stamp" rather than authored
    twice. It cannot be, literally: the stamp is a TypeScript transform in the browser, and
    no Python seed can call it. Worse, a seed that CALLED anything would stop being a plain
    module-level literal, and `test_seed_lockstep` reads the local twin with `ast` — so the
    cross-plane guard would go blind, which is the very trap the checklist warns about.

    So the seed carries the transform's RECORDED OUTPUT, and this suite is what keeps that
    claim honest: the Slack lane's steps must be the standalone default's steps, in the same
    order, with the same types and the SAME PROSE OBJECTS, differing only where the copy is
    supposed to differ — the trigger dropped, and its bindings remapped onto the parent's.

    What this does NOT give us: a guarantee that the two stay identical if someone edits one
    seed and not the other. It gives us a test that goes red when they do, which is the same
    guarantee `test_seed_lockstep` gives across planes.
    """

    def test_the_lane_is_the_default_minus_its_trigger(self):
        from ..debug_seed import _DEBUG_NODES

        default_body = [n for n in _DEBUG_NODES if n['type'] != 'trigger']
        lane = [_node(nid) for nid in _DEBUG_LANE if nid != 'ackdebug']
        self.assertEqual(len(lane), len(default_body))
        self.assertEqual([n['type'] for n in lane], [n['type'] for n in default_body])
        self.assertEqual(
            [n['config']['label'] for n in lane],
            [n['config']['label'] for n in default_body],
        )

    def test_the_lanes_bindings_are_the_defaults_with_the_trigger_REMAPPED(self):
        """`{{ incident.x }}` → `{{ start.x }}`, and nothing else changed. This is the one
        rewrite the stamp has to get right, and it is why the default's trigger is called
        `incident` rather than `start`: a rename to the same id would prove nothing."""
        from ..debug_seed import _DEBUG_NODES

        default_body = [n for n in _DEBUG_NODES if n['type'] != 'trigger']
        lane = [_node(nid) for nid in _DEBUG_LANE if nid != 'ackdebug']
        for mine, theirs in zip(lane, default_body, strict=True):
            for key, value in (theirs['config'].get('cfg') or {}).items():
                if not isinstance(value, str):
                    continue
                # the two rewrites the stamp makes: the trigger remapped onto the parent's,
                # and every reference to a copied step prefixed
                expected = value.replace('{{ incident', '{{ start')
                for other in _DEBUG_NODES:
                    expected = expected.replace(
                        '{{ ' + other['id'] + '.', '{{ ' + _PREFIX + other['id'] + '.'
                    )
                self.assertEqual(
                    (mine['config'].get('cfg') or {}).get(key),
                    expected,
                    f'{mine["id"]}.{key} is not the default’s value with the trigger remapped',
                )

    def test_the_ack_is_the_ONLY_step_the_lane_owns(self):
        """Everything else is a copy. The ack is parent-owned because acknowledging a thread
        is the one step a workflow fired from an alert cannot have — and it stays, because
        what it says (a change will be drafted for you to approve) is not something the 👀
        on arrival can say."""
        from ..debug_seed import _DEBUG_NODES

        copied = {f'{_PREFIX}{n["id"]}' for n in _DEBUG_NODES if n['type'] != 'trigger'}
        owned = [nid for nid in _DEBUG_LANE if nid not in copied]
        self.assertEqual(owned, ['ackdebug'])
