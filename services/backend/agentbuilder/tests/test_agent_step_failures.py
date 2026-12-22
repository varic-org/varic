"""An agent step that FAILS: what it publishes, and when the node is failed.

1. A degraded agent step still satisfies the bindings the steps after it declare, driven
   end to end through the real executor.
2. A confidently-identified vendor refusal (out of credit, rejected key) FAILS its node with
   the vendor's own sentence; anything unrecognised keeps degrading rather than being
   mislabelled.

NO MODEL RUNS HERE: every assertion is about WIRING, which field a step publishes and which
exception becomes which node status.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_agent_step_failures
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from llm_core.providers.base import VendorRefused, refuse_sdk

from ..fixtures import project_for
from ..models import Connection, NodeRun, Skill, WorkflowDefinition, WorkflowRun
from ..run_builder import run_definition


def _give_key(project, user):
    return Connection.objects.create(
        project=project,
        owner=user,
        integration='anthropic',
        name='anthropic',
        secret_config={'api_key': 'x'},
    )


class DegradedAgentStepSatisfiesItsBindings(TestCase):
    """A diagnosis-shaped agent step, and a step after it binding the field that step is
    contracted to publish. The model throws; the step still publishes what is bound.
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
