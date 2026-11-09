"""H1: the credential run-gate must also block the RUNNER CLAIM path.

`_assert_run_allowed` only gates the three UI run-creation paths. A ticket can reach
'queued' by non-UI paths (direct status patch, seed/import, admin); when
CREDENTIAL_RUN_GATE_ENFORCED is on, next_job / next_job_v2 must refuse to claim it
(return 204, never start compute) if the project's creds aren't valid.

DB-GATED: these are Django TestCases needing the Postgres `db` host (docker compose).
They will be skipped/error locally where `db` is unreachable; run in the backend
container / CI. The pure-logic gate is also asserted in test_credentials_valid_predicate
below, which needs no DB rows beyond the ones it creates.

Run:
    cd backend && DJANGO_SETTINGS_MODULE=config.settings \
        ../.venv/bin/python -m unittest devtools.tests.test_claim_gate -v
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from credentials_core import VALIDATED_AT, VALIDATION_ERROR
from devtools.api import _credentials_valid
from devtools.factories import give_anthropic, give_github, mkproject, project_connections
from devtools.models import (
    DevToolsTicket,
    Project,
    ProjectCredential,
    Run,
    RunJob,
    RunnerToken,
)


def _ticket(project, owner, tid='T-1', status='queued'):
    return DevToolsTicket.objects.create(
        id=tid,
        project=project,
        owner=owner,
        status=status,
        what_to_do='do',
        acceptance_criteria='ac',
    )


@tag('desktop')
class ClaimGateTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='u1')
        self.project = mkproject(
            harness_id='claude',
            owner=self.user,
            name='p',
            github_repo='octo/hello',
        )
        self.token = RunnerToken.objects.create(project=self.project)

    def _claim(self, path='/api/devtools/runner/next-job/'):
        return self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {self.token.token}')

    def _set_creds(self, github_valid, anthropic_valid):
        if github_valid:
            give_github(self.project, 'ghp_x', validated=True)
        if anthropic_valid:
            give_anthropic(self.project, 'sk-ant-x', validated=True)

    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=True)
    def test_claim_blocked_when_creds_invalid_v1(self):
        self._set_creds(github_valid=True, anthropic_valid=False)  # half-set → invalid
        _ticket(self.project, self.user)
        resp = self._claim()
        self.assertEqual(resp.status_code, 204)
        # No compute started: ticket stays queued, no Run / RunJob created.
        self.assertEqual(DevToolsTicket.objects.get(id='T-1').status, 'queued')
        self.assertEqual(Run.objects.count(), 0)
        self.assertEqual(RunJob.objects.count(), 0)

    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=True)
    def test_claim_blocked_when_creds_invalid_v2(self):
        self._set_creds(github_valid=False, anthropic_valid=True)
        _ticket(self.project, self.user)
        resp = self._claim('/api/devtools/runner/next-job-v2/')
        self.assertEqual(resp.status_code, 204)
        self.assertEqual(DevToolsTicket.objects.get(id='T-1').status, 'queued')
        self.assertEqual(Run.objects.count(), 0)

    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=True)
    def test_claim_allowed_when_creds_valid(self):
        self._set_creds(github_valid=True, anthropic_valid=True)
        _ticket(self.project, self.user)
        resp = self._claim()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(DevToolsTicket.objects.get(id='T-1').status, 'in_progress')
        self.assertEqual(Run.objects.count(), 1)

    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=False)
    def test_gate_off_claims_without_creds(self):
        # Escape hatch: gate off → ambient creds, claim proceeds even with no creds row.
        _ticket(self.project, self.user)
        resp = self._claim()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(DevToolsTicket.objects.get(id='T-1').status, 'in_progress')


@tag('desktop')
class LocalClaimGateTests(TestCase):
    """The prod blocker (bridge plan §0(d)): a local-execution twin holds a GitHub
    token and NO model key — the model credential lives on the registrant's machine.
    With the gate enforced, _credentials_valid must vouch for the GitHub credential
    alone on a LOCAL project, while a CLOUD project with the same github-only creds
    still refuses to claim."""

    def setUp(self):
        self.user = User.objects.create(username='u_local')
        self.project = mkproject(
            harness_id='claude',
            owner=self.user,
            name='pl',
            github_repo='octo/hello',
            execution_mode=Project.ExecutionMode.LOCAL,
        )
        self.token = RunnerToken.objects.create(project=self.project)
        give_github(self.project, 'ghp_x', validated=True)

    def _claim(self, path='/api/devtools/runner/next-job/'):
        return self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {self.token.token}')

    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=True)
    def test_gate_on_local_github_only_claims_v1(self):
        _ticket(self.project, self.user)
        resp = self._claim()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(DevToolsTicket.objects.get(id='T-1').status, 'in_progress')
        self.assertEqual(Run.objects.count(), 1)

    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=True)
    def test_gate_on_local_github_only_claims_v2(self):
        _ticket(self.project, self.user)
        resp = self._claim('/api/devtools/runner/next-job-v2/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(DevToolsTicket.objects.get(id='T-1').status, 'in_progress')

    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=True)
    def test_gate_on_cloud_github_only_still_refuses(self):
        # The widening is local-scoped: the same github-only creds on a CLOUD
        # project must keep refusing — the fleet would bill a model key that
        # does not exist.
        Project.objects.filter(pk=self.project.pk).update(
            execution_mode=Project.ExecutionMode.CLOUD
        )
        _ticket(self.project, self.user)
        resp = self._claim()
        self.assertEqual(resp.status_code, 204)
        self.assertEqual(Run.objects.count(), 0)

    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=True)
    def test_gate_on_local_without_github_still_refuses(self):
        # Local never means "no gate at all": delivery needs the GitHub credential,
        # and it is the one thing the backend CAN vouch for.
        # The stamp lives on the record that ACTS, so an unvalidated credential is one
        # whose connection carries `validated_at: None` — a RECORDED failure, distinct from
        # an unstamped row, which reads as valid because nobody has asked yet.
        project_connections(self.project).filter(integration='github').update(
            public_config={VALIDATED_AT: None, VALIDATION_ERROR: 'HTTP 401'}
        )
        _ticket(self.project, self.user)
        resp = self._claim()
        self.assertEqual(resp.status_code, 204)
        self.assertEqual(Run.objects.count(), 0)


class CredentialsValidPredicateTests(TestCase):
    """The shared validity predicate used by both UI and claim gates."""

    def setUp(self):
        self.user = User.objects.create(username='u2')
        self.project = mkproject(
            harness_id='claude',
            owner=self.user,
            name='p2',
            github_repo='octo/hello',
        )

    def test_no_credential_row_is_invalid(self):
        self.assertFalse(_credentials_valid(self.project))

    def test_both_valid_is_valid(self):
        give_github(self.project, 'ghp_x', validated=True)
        give_anthropic(self.project, 'sk-ant-x', validated=True)
        self.assertTrue(_credentials_valid(self.project))

    def test_a_recorded_validation_failure_is_invalid(self):
        """`validated_at: None` on the acting record is a failure somebody wrote down.
        An UNSTAMPED record is silence and reads as valid — the two must not collapse, or
        every project whose credential nobody has checked yet is refused every claim."""
        give_github(self.project, 'ghp_x', validated=False, error='HTTP 401')
        give_anthropic(self.project, 'sk-ant-x', validated=False, error='HTTP 401')
        self.assertFalse(_credentials_valid(self.project))


class HarnessAwareCredentialGateTests(TestCase):
    """Widened gate: a project's credential requirement follows what the RESOLVED
    harness actually needs — an OpenAI-only project on a GPT-only harness must be
    runnable, and a claude-model harness still demands the Anthropic key."""

    def setUp(self):
        self.user = User.objects.create(username='u3')
        self.project = mkproject(
            harness_id='claude',
            owner=self.user,
            name='p3',
            github_repo='octo/hello',
        )

    def _cred(self, github=True, anthropic=False, providers=None):
        if github:
            give_github(self.project, 'ghp_x', validated=True)
        if anthropic:
            give_anthropic(self.project, 'sk-ant-x', validated=True)
        cred = ProjectCredential.objects.create(project=self.project)
        if providers:
            cred.extra_provider_keys = providers
            cred.save()
        return cred

    def _harness(self, hid, worker, review):
        from devtools.models import DevToolsHarness

        h = DevToolsHarness.objects.create(
            id=hid,
            name=hid,
            owner=self.user,
            worker_model=worker,
            review_model=review,
        )
        self.project.harness = h
        self.project.save(update_fields=['harness'])
        return h

    def test_gpt_only_harness_validates_on_the_openai_key_alone(self):
        self._harness('cg-gpt', 'gpt-5.6-sol', 'gpt-5.6-sol')
        self._cred(github=True, anthropic=False, providers={'openai': 'sk-o'})
        self.assertTrue(_credentials_valid(self.project))

    def test_gpt_only_harness_without_the_openai_key_is_invalid(self):
        # A valid Anthropic key does NOT satisfy a harness that never bills to it.
        self._harness('cg-gpt2', 'gpt-5.6-sol', 'gpt-5.6-sol')
        self._cred(github=True, anthropic=True)
        self.assertFalse(_credentials_valid(self.project))

    def test_mixed_harness_needs_every_provider_it_names(self):
        self._harness('cg-mix', 'claude-haiku-4-5-20251001', 'gpt-5.6-sol')
        cred = self._cred(github=True, anthropic=True)
        self.assertFalse(_credentials_valid(self.project))
        cred.extra_provider_keys = {'openai': 'sk-o'}
        cred.save()
        self.assertTrue(_credentials_valid(self.project))

    def test_no_harness_fk_is_no_ai_whatever_keys_are_stored(self):
        """R577: no AI chosen selects nothing. A key on the project never picks one for it."""
        Project.objects.filter(pk=self.project.pk).update(harness=None)
        self.project.refresh_from_db()
        self._cred(github=True, anthropic=True, providers={'openai': 'sk-o'})
        self.assertFalse(_credentials_valid(self.project))

    def test_a_project_with_no_keys_at_all_is_still_invalid(self):
        # The widening above must not become "anything validates". No provider key of
        # any kind -> nothing can be billed -> the gate still refuses.
        self._cred(github=True, anthropic=False)
        self.assertFalse(_credentials_valid(self.project))
