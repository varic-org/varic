"""A Slack-triggered run that FAILS still tells the thread.

THE RUN THIS EXISTS FOR (uat, 2026-09-14). A person asked varic to look into something. The
`Investigate` step spent $1.10 over 15 model calls, threw on the sixteenth, and settled
**Succeeded** — because a failed agent step returned a stub dict that nothing reads as a
failure. The stub carried neither `output` nor `report`, so the very next step died on
`no field 'report' in 'dar_investigate.report'`, the gate after it died the same way, and the
person who asked got **silence**. One defect produced both halves of the worst pair: a green
step and no answer.

WHAT IS PINNED HERE, and why each is whole-graph rather than one-lane. The predecessor of
this file (`test_default_workflows.SlackGraphFailurePathTests`) pinned exactly one node —
`fix` — under the docstring "the fix/build lane never ends in silence". It was right about
the rule and wrong about the scope: the same hole was open on the debug lane the whole time,
one lane over, and nothing looked. So the invariant here is stated over the GRAPH:

1. A degraded agent step still satisfies the bindings the steps after it declare — the exact
   reported failure, driven end to end through the real executor.
2. Every outcome-producing step on every lane either routes its failure to a step that POSTS,
   or has already been answered on every path that reaches it. An ack does not count: "I'll
   come back with what I find" followed by nothing is the complaint, not the fix.
3. A confidently-identified vendor refusal (out of credit, rejected key) FAILS its node with
   the vendor's own sentence; anything unrecognised keeps degrading rather than being
   mislabelled.

NO MODEL RUNS HERE, and that is honest for what is being tested rather than a shortcut
(docs/BUILDING_SMART_FEATURES.md R1). Every assertion below is about WIRING — which field a
step publishes, which edge a failure follows, which exception becomes which node status. What
the model SAYS is not in scope and nothing here should ever be quoted as evidence that it is
any good.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_slack_never_silent
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from llm_core.providers.base import VendorRefused, refuse_sdk

from .. import slack_seed
from ..fixtures import project_for
from ..models import Connection, NodeRun, Skill, WorkflowDefinition, WorkflowRun
from ..run_builder import run_definition

_NODES = {n['id']: n for n in slack_seed._SLACK_NODES}
_EDGES = slack_seed._SLACK_EDGES

#: The steps whose whole job is to produce the lane's OUTCOME — the ones a person is waiting
#: on. A failure in any of them is what leaves a thread hanging; a failure in a classifier or
#: an ack does not, because the lane has not promised an answer yet.
_OUTCOME_TYPES = ('agent', 'launch_run')

#: Replies that ANSWER. Membership is asserted below, so a renamed step fails loudly here
#: rather than quietly shrinking what "never silent" covers.
_ANSWERING = {'respondreply', 'fixreply', 'dar_diagreply', 'dar_debugreply'}

#: Replies that only ACKNOWLEDGE. Deliberately NOT answers: the reported run had `ackdebug`
#: post "Looking into it — I'll come back with what I find 👀" and then never came back. A
#: graph that counted that as having told the thread would call the reported bug a pass.
_ACKS = {'ack', 'ackfix', 'ackdebug'}

#: `summarize` is a KNOWN, UNCLOSED gap and is named here so it stays visible.
#: The fix lane's only reply after it is `fixreply`, which sits behind `fix`. Routing
#: `summarize`'s failure there would give `fixreply` a second predecessor, and two
#: predecessors switch the executor from "bind the one upstream output" to a fan-in dict
#: keyed by node id — which `_slack_body` would render as no answer at all, breaking the
#: HAPPY path to fix a rare one. Closing it properly needs a reply node of its own on the
#: fix lane. Until then a `summarize` that hard-fails ends the run after "On it".
#: Fix A still improves the common case: a DEGRADED summarize now publishes `output`, so
#: the approval gate binds and a human reads the honest note instead of the run dying.
_KNOWN_SILENT = {'summarize'}


def _give_key(project, user):
    return Connection.objects.create(
        project=project,
        owner=user,
        integration='anthropic',
        name='anthropic',
        secret_config={'api_key': 'x'},
    )


def _out_edges(node_id, branch=None):
    return [
        e
        for e in _EDGES
        if e['source'] == node_id and (branch is None or e.get('branch') == branch)
    ]


def _cfg(node_id):
    return (_NODES[node_id]['config'].get('cfg') or {}) if node_id in _NODES else {}


def _reaches_answer(starts):
    """True when an ANSWERING reply is reachable from any of `starts` along any edge."""
    seen, stack = set(), list(starts)
    while stack:
        nid = stack.pop()
        if nid in seen:
            continue
        seen.add(nid)
        if nid in _ANSWERING:
            return True
        stack.extend(e['target'] for e in _out_edges(nid))
    return False


def _answered_before(node_id):
    """True when EVERY path from the trigger to `node_id` already passed through an
    answering reply. Walks forward from `start` and propagates "has been answered" as an
    AND across incoming paths, so one unanswered route is enough to make this False."""
    answered = {}
    order, seen, stack = [], set(), ['start']
    while stack:  # topological-ish walk; the seed graph is a DAG
        nid = stack.pop()
        if nid in seen:
            continue
        seen.add(nid)
        order.append(nid)
        stack.extend(e['target'] for e in _out_edges(nid))
    for _ in range(len(order) + 1):  # relax until stable — cheap at this size
        for nid in order:
            incoming = [e['source'] for e in _EDGES if e['target'] == nid]
            if not incoming:
                answered[nid] = False
                continue
            answered[nid] = all(answered.get(src, False) or src in _ANSWERING for src in incoming)
    return answered.get(node_id, False)


class TheThreadIsNeverLeftSilent(SimpleTestCase):
    """The whole-graph invariant, over every lane at once.

    Structural on purpose: a lane added later is covered the moment its steps appear in
    `_SLACK_NODES`, with nobody having to remember to extend a test."""

    def test_the_named_reply_sets_still_match_the_graph(self):
        for nid in _ANSWERING | _ACKS:
            self.assertIn(nid, _NODES, f'{nid} is gone — update this test, do not delete it')
            # `ack` is the 👀 REACTION that lands before the classifier; the rest post text.
            self.assertIn(_cfg(nid).get('capability'), ('reply', 'react'), f'{nid} went quiet')
        self.assertFalse(_ANSWERING & _ACKS, 'a step cannot both ack and answer')
        for nid in _ANSWERING:
            self.assertEqual(_cfg(nid).get('capability'), 'reply', f'{nid} no longer answers')

    def test_every_outcome_step_on_every_lane_routes_its_failure_to_a_reply(self):
        checked = []
        for node in slack_seed._SLACK_NODES:
            nid = node['id']
            if node['type'] not in _OUTCOME_TYPES or nid in _KNOWN_SILENT:
                continue
            checked.append(nid)
            if _answered_before(nid):
                continue  # the thread already has its answer; a later failure is not silence
            self.assertEqual(
                _cfg(nid).get('on_failure'),
                'continue',
                f'{nid} can fail with nothing said yet, and does not route its failure — '
                'the run dies and the thread never hears back',
            )
            targets = [e['target'] for e in _out_edges(nid, branch='failure')]
            self.assertTrue(targets, f'{nid} declares on_failure but no failure edge')
            self.assertTrue(
                _reaches_answer(targets),
                f"{nid}'s failure route {targets} never reaches a step that posts",
            )
        # The lanes this must have covered. A graph that stopped containing them is a graph
        # this test is no longer checking, which must be loud rather than green.
        for nid in ('respond', 'dar_investigate', 'fix', 'dar_debugfix'):
            self.assertIn(nid, checked, f'{nid} is no longer an outcome step — update this test')

    def test_the_investigate_step_routes_its_failure_to_the_diagnosis_reply(self):
        """Defect D, named on its own because fixing the stub alone does not fix the silence:
        an investigate that fails HONESTLY just moves the death one node earlier."""
        self.assertEqual(_cfg('dar_investigate').get('on_failure'), 'continue')
        self.assertEqual(
            [e['target'] for e in _out_edges('dar_investigate', branch='failure')],
            ['dar_diagreply'],
        )

    def test_the_debug_gate_survives_an_investigation_that_failed(self):
        """Defect C. The gate binds `{{ dar_investigate.output }}`, which a routed failure
        does not carry — so without `on_failure` its binding error killed the whole run one
        step after the thread had finally been told something."""
        self.assertEqual(_cfg('dar_debuggate').get('on_failure'), 'continue')

    def test_the_gate_failure_never_reaches_the_coding_run(self):
        """The other half of the same change, and the more important half: `on_failure` on a
        GATE must not become a way around it. No failure edge, so an unapproved gate ends the
        run — the thread already has its diagnosis by then."""
        self.assertEqual(_out_edges('dar_debuggate', branch='failure'), [])

    def test_no_diagnosis_reply_hardcodes_a_binding_it_cannot_survive(self):
        """Defect B. A `{{ }}` in `body` is resolved BEFORE the node runs, so a missing field
        fails the reply outright — which is silence in a thread. These steps fall through to
        `_slack_body`, which has a sentence for every shape including a routed failure."""
        for nid in ('dar_diagreply', 'dar_debugreply', 'respondreply', 'fixreply'):
            self.assertNotIn('body', _cfg(nid), f'{nid} hardcodes a body it cannot always bind')


class DegradedAgentStepSatisfiesItsBindings(TestCase):
    """Defect A, driven end to end through the real executor — the reported failure itself.

    A two-node graph in the debug lane's shape: a diagnosis-shaped agent step, and a step
    after it binding the field that step is contracted to publish. The model throws. Before
    the fix the agent settles DONE with neither `output` nor `report`, and the binding dies.
    """

    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='varic', github_repo='o/r')
        # The Postmortem contract, as the seed selects it: `report`/`detail`/`headline` are
        # composed from these by `debug_reply.with_report`.
        self.skill = Skill.objects.create(
            project=self.project,
            owner=self.user,
            name='Postmortem',
            body='diagnose it',
            returns=['headline', 'diagnosis', 'confidence', 'suspected_files[]', 'evidence[]'],
        )

    def _wf(self, binding):
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='debug-lane',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {
                    'id': 'inv',
                    'type': 'agent',
                    'config': {'cfg': {'skills': f'[{self.skill.id}]', 'input': '{{ start }}'}},
                },
                {
                    'id': 'after',
                    'type': 'gate',
                    'config': {'cfg': {'require_approval': 'false', 'input': binding}},
                },
            ],
            edges=[
                {'source': 'start', 'target': 'inv'},
                {'source': 'inv', 'target': 'after'},
            ],
        )

    def _degraded(self, binding):
        _give_key(self.project, self.user)
        with patch('agentbuilder.run_builder._run_agent', side_effect=RuntimeError('overloaded')):
            return run_definition(
                self._wf(binding), owner=self.user, project=self.project, trigger_payload={}
            )

    def test_the_reported_failure_cannot_recur(self):
        """`no field 'report' in 'dar_investigate.report'` — verbatim, one lane over."""
        run = self._degraded('{{ inv.report }}')
        inv = run.node_runs.get(node_id='inv')
        self.assertEqual(inv.status, NodeRun.Status.DONE)
        self.assertNotEqual(
            run.status,
            WorkflowRun.Status.FAILED,
            f'the run died after a DEGRADED step: {run.error}',
        )
        self.assertNotIn('binding error', (run.error or '').lower())

    def test_a_degraded_diagnosis_publishes_every_field_its_reply_binds(self):
        out = self._degraded('{{ inv.output }}').node_runs.get(node_id='inv').outputs
        self.assertTrue(out.get('stub'))
        for field in ('output', 'report', 'headline', 'detail'):
            self.assertIn(field, out, f'a degraded diagnosis publishes no {field}')
        self.assertTrue(str(out['output']).strip(), 'output is present but empty')

    def test_the_degraded_text_says_it_could_not_run_and_invents_no_diagnosis(self):
        out = self._degraded('{{ inv.output }}').node_runs.get(node_id='inv').outputs
        self.assertIn('could not run', out['note'])
        self.assertIn('could not run', out['output'])
        # The one thing worse than saying nothing: saying something made up.
        self.assertIn('overloaded', out['output'], 'the real reason is not carried through')
        self.assertEqual(out.get('confidence', ''), '', 'a step that never ran claims confidence')
        self.assertFalse(out.get('suspected_files'), 'a step that never ran names suspects')


class AnthropicFailuresAreNamedOrDegraded(SimpleTestCase):
    """Classification, and the restraint that has to come with it.

    Getting this wrong in the CONFIDENT direction is the worse error: telling someone they
    are out of API credit when a source dropped costs them the real diagnosis and gives them
    no way to tell it is wrong. So only the vendor's own named refusals are named."""

    def _err(self, status, err_type, message='boom'):
        import anthropic
        import httpx2 as httpx

        envelope = {'type': 'error', 'error': {'type': err_type, 'message': message}}
        response = httpx.Response(
            status,
            request=httpx.Request('POST', 'https://api.anthropic.com/v1/messages'),
            json=envelope,
        )
        return anthropic.APIStatusError(f'Error code: {status}', response=response, body=envelope)

    def test_out_of_credit_is_named_as_out_of_credit(self):
        refusal = refuse_sdk('anthropic', self._err(402, 'billing_error'))
        self.assertIsInstance(refusal, VendorRefused)
        self.assertIn('out of API credit', str(refusal))

    def test_out_of_credit_arriving_as_a_400_is_still_named(self):
        refusal = refuse_sdk(
            'anthropic',
            self._err(400, 'invalid_request_error', 'Your credit balance is too low to access…'),
        )
        self.assertIsInstance(refusal, VendorRefused)
        self.assertIn('out of API credit', str(refusal))

    def test_a_rejected_key_and_a_rate_limit_are_named_and_are_different_sentences(self):
        auth = refuse_sdk('anthropic', self._err(401, 'authentication_error'))
        limit = refuse_sdk('anthropic', self._err(429, 'rate_limit_error'))
        self.assertIn('reconnect', str(auth))
        self.assertIn('rate-limiting', str(limit))
        self.assertNotEqual(str(auth), str(limit))

    def test_an_unrecognised_400_is_NOT_called_a_billing_problem(self):
        """A down MCP source 400s the whole request without saying which server it was.
        Mislabelling that as "out of credit" is the failure mode this restraint exists for."""
        self.assertIsNone(
            refuse_sdk(
                'anthropic',
                self._err(400, 'invalid_request_error', 'mcp server "sentry" is unreachable'),
            )
        )

    def test_transient_and_unknown_failures_stay_unnamed_so_they_keep_degrading(self):
        for status, kind in ((500, 'api_error'), (529, 'overloaded_error')):
            self.assertIsNone(refuse_sdk('anthropic', self._err(status, kind)), status)
        self.assertIsNone(refuse_sdk('anthropic', RuntimeError('socket closed')))
        self.assertIsNone(refuse_sdk('anthropic', TimeoutError()))


class ClassifiedRefusalFailsTheNodeLoudly(TestCase):
    """The half that matters at the surface: a named refusal is a FAILED node carrying the
    vendor's sentence (R12), not a stub that settles green."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='varic', github_repo='o/r')
        _give_key(self.project, self.user)

    def _wf(self):
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {'id': 'say', 'type': 'agent', 'config': {'cfg': {'skills': '[]'}}},
            ],
            edges=[{'source': 'start', 'target': 'say'}],
        )

    def _run_with(self, exc):
        with patch('agentbuilder.run_builder._run_agent', side_effect=exc):
            return run_definition(
                self._wf(),
                owner=self.user,
                project=self.project,
                trigger_payload={'text': 'hi', 'text_with_replies': 'hi'},
            )

    def test_out_of_credit_fails_the_node_with_the_vendors_sentence(self):
        run = self._run_with(
            VendorRefused(
                'anthropic', 'Anthropic would not run this step: the account is out of API credit.'
            )
        )
        say = run.node_runs.get(node_id='say')
        self.assertEqual(say.status, NodeRun.Status.FAILED)
        self.assertIn('out of API credit', say.outputs.get('error', {}).get('message', ''))

    def test_an_unrecognised_error_still_degrades_and_is_not_mislabelled(self):
        run = self._run_with(RuntimeError('connection reset by peer'))
        say = run.node_runs.get(node_id='say')
        self.assertEqual(say.status, NodeRun.Status.DONE)
        self.assertTrue(say.outputs['stub'])
        self.assertNotIn('credit', say.outputs['note'].lower())
        self.assertIn('connection reset', say.outputs['note'])


class AnExistingProjectGetsTheNewRouting(TestCase):
    """THE HALF THAT DECIDES WHETHER ANY OF THIS REACHES ANYONE.

    Changing a seed does not rewrite graphs that already exist. `_upgrade_seeded_graph`
    rewires a row only when its edge list byte-matches a shape we shipped, and the shape a
    live project is on — the ack-era lane of 2026-09-13 — was not in `LEGACY_EDGES` at all
    until this change added it. Without that pin the fix ships and the one project that
    reported the bug stays exactly as broken as it was.

    Both halves are asserted, because they fail independently and either one alone is
    useless: the EDGES must gain the failure route, and the agent STEPS must gain the
    `on_failure` that lets them follow it. A graph wired for a route nothing routes to is
    the same silence with more edges in it.
    """

    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='varic', github_repo='o/r')
        from ..default_workflows import SLACK_MENTION_KEY, ensure_default_workflows

        self._ensure = lambda p: ensure_default_workflows(p, include_deprecated=True)
        self._key = SLACK_MENTION_KEY
        self._ensure(self.project)

    def _rolled_back_to_the_shipped_shape(self):
        """The row exactly as a project that was seeded before this change holds it."""
        from ..seed_legacy_graphs import LEGACY_EDGES

        d = WorkflowDefinition.objects.get(project=self.project, seed_key=self._key)
        was = LEGACY_EDGES[self._key][0]  # the generation this change supersedes
        nodes = []
        for n in d.nodes:
            cfg = dict((n.get('config') or {}).get('cfg') or {})
            if n['id'] in ('dar_investigate', 'respond', 'dar_debuggate'):
                cfg.pop('on_failure', None)
            if n['id'] == 'dar_diagreply':
                cfg['body'] = '{{ dar_investigate.report }}'
            if n['id'] == 'dar_debugreply':
                cfg['body'] = (
                    '{{ dar_investigate.headline }}\n\nFix is up for review: '
                    '{{ dar_debugfix.pr_url }}'
                )
            nodes.append({**n, 'config': {**n['config'], 'cfg': cfg}})
        d.nodes, d.edges, d.customized = nodes, was, True
        d.save(update_fields=['nodes', 'edges', 'customized'])
        return d

    def test_the_row_a_live_project_holds_is_still_one_we_recognise(self):
        """If this fails, every assertion below is vacuous and the fix reaches nobody."""
        from ..seed_legacy_graphs import LEGACY_EDGES

        d = self._rolled_back_to_the_shipped_shape()
        self.assertIn(d.edges, LEGACY_EDGES[self._key], 'the shipped shape is not pinned')

    def test_an_existing_row_gains_the_investigate_failure_route(self):
        d = self._rolled_back_to_the_shipped_shape()
        self._ensure(self.project)
        d.refresh_from_db()
        self.assertIn(
            {'source': 'dar_investigate', 'target': 'dar_diagreply', 'branch': 'failure'},
            d.edges,
            'the graph was not rewired — a live project keeps the silence',
        )

    def test_an_existing_row_gains_the_on_failure_that_makes_the_edge_fire(self):
        """The agent half. `_upgrade_seeded_graph` carries agent steps across UNTOUCHED, so
        this is a different pass with different provenance — and an edge whose source never
        emits `failure` is decoration."""
        d = self._rolled_back_to_the_shipped_shape()
        self._ensure(self.project)
        d.refresh_from_db()
        by_id = {n['id']: (n['config'].get('cfg') or {}) for n in d.nodes}
        for nid in ('dar_investigate', 'respond'):
            self.assertEqual(
                by_id[nid].get('on_failure'),
                'continue',
                f'{nid} cannot follow the failure edge the rewire just gave it',
            )
        self.assertEqual(by_id['dar_debuggate'].get('on_failure'), 'continue')

    def test_an_existing_rows_replies_stop_binding_what_they_cannot_resolve(self):
        d = self._rolled_back_to_the_shipped_shape()
        self._ensure(self.project)
        d.refresh_from_db()
        by_id = {n['id']: (n['config'].get('cfg') or {}) for n in d.nodes}
        for nid in ('dar_diagreply', 'dar_debugreply'):
            self.assertNotIn('body', by_id[nid], f'{nid} still hardcodes its body')
        self.assertEqual(by_id['dar_diagreply'].get('details_field'), 'detail')

    def test_a_human_who_rewired_the_graph_is_still_left_alone(self):
        """The upgrade must not become a way to overwrite somebody's canvas."""
        d = self._rolled_back_to_the_shipped_shape()
        d.edges = [e for e in d.edges if e['source'] != 'gate']
        d.save(update_fields=['edges'])
        self._ensure(self.project)
        d.refresh_from_db()
        self.assertNotIn(
            {'source': 'dar_investigate', 'target': 'dar_diagreply', 'branch': 'failure'},
            d.edges,
            'a graph a human rewired was overwritten',
        )
