"""A harness role can be an OpenRouter model (`openrouter/<vendor>/<model>`), and a ticket run
on it is handed OpenRouter's credential and no other: the project's own key on its own
machine, a job token and Varic's relay address under a box, nothing when no key is held.

Run: SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_openrouter_ticket_runs
     infra/scripts/backend_tests.sh devtools.tests.test_openrouter_ticket_runs"""

import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from .. import api
from ..factories import attach_box, mkproject
from ..harness import resolve
from ..models import (
    DevToolsHarness,
    HostWork,
    JobLlmToken,
    Project,
    ProjectCredential,
    RunnerToken,
    Workspace,
)

GATEWAY = 'openrouter/anthropic/claude-sonnet-4.5'
FREE = 'openrouter/meta-llama/llama-3.3-70b-instruct:free'
ROW = {'worker_model': GATEWAY, 'review_model': FREE, 'agent_models': {'bughunter': GATEWAY}}


def hold(project, **keys):
    cred, _ = ProjectCredential.objects.get_or_create(project=project)
    cred.extra_provider_keys = keys
    cred.save()


@tag('desktop')
class AHarnessRoleOnOpenRouter(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('or-run', 'or@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.client.force_login(self.user)

    def post(self, **body):
        return self.client.post(
            '/api/devtools/harnesses/',
            data=json.dumps({'name': 'Gateway', **body}),
            content_type='application/json',
        )

    def test_the_harness_api_stores_it_for_every_role(self):
        res = self.post(**ROW)
        self.assertEqual(res.status_code, 200, res.content[:300])
        saved = DevToolsHarness.objects.get(name='Gateway')
        self.assertEqual(
            (saved.worker_model, saved.review_model, saved.agent_models),
            (GATEWAY, FREE, {'bughunter': GATEWAY}),
        )

    def test_the_roster_a_role_picker_reads_names_every_gateway(self):
        from .. import model_catalog_gen as catalog

        self.assertTrue(catalog.NAMESPACES)
        self.assertLessEqual(set(catalog.NAMESPACES), api.RUNNABLE_RUNTIMES)

    def test_an_id_that_is_not_one_openrouter_model_is_refused(self):
        for bad in ('openrouter/novendor', 'openrouter/anthropic/', 'openrouter//x',
                    'openrouter/anthropic/claude x', 'openrouter/anthropic/' + 'x' * 80):  # fmt: skip
            for body in ({'worker_model': bad, 'review_model': 'claude-opus-5-5'},
                         {'worker_model': 'claude-opus-5-5', 'review_model': 'claude-opus-5-5',
                          'agent_models': {'bughunter': bad}}):  # fmt: skip
                with self.subTest(bad=bad, body=body):
                    self.assertEqual(self.post(**body).status_code, 400)
        self.assertFalse(DevToolsHarness.objects.filter(name='Gateway').exists())

    def test_it_can_run_exactly_when_an_openrouter_key_is_held(self):
        # The rule every provider follows: "mine" shadows the team's harness only when it runs.
        def runs(row):  # the row as stored now, not the one this instance read earlier
            return resolve.runnable(row, Project.objects.get(pk=self.project.pk))

        hold(self.project, google='AIza-other-vendor')
        self.assertFalse(runs(ROW))
        hold(self.project, openrouter='sk-or-held')
        self.assertTrue(runs(ROW))
        self.assertFalse(runs({**ROW, 'review_model': 'gemini-4-hydrogen'}))


@override_settings(PUBLIC_APP_URL='https://varic.test')
class TheClaimForAnOpenRouterRun(TestCase):
    def setUp(self):
        self.project = mkproject(
            owner=User.objects.create(username='dev'),
            name='acme',
            github_repo='o/acme',
            execution_mode='cloud',
        )
        self.project.harness = DevToolsHarness.objects.create(
            id='zz-gateway', name='Gateway', owner=self.project.owner, **ROW
        )
        self.project.save(update_fields=['harness'])

    def claim(self):
        token, _ = RunnerToken.objects.get_or_create(project=self.project)
        return self.client.get(
            '/api/devtools/runner/credentials/', HTTP_AUTHORIZATION=f'Bearer {token.token}'
        )

    def boxed(self):
        host = attach_box(self.project, work_kinds=['setup', 'tickets'])
        Workspace.objects.filter(pk=self.project.workspace_id).update(runs_on=Workspace.RunsOn.BOX)
        return HostWork.objects.create(
            project=self.project,
            workspace_id=self.project.workspace_id,
            kind=HostWork.Kind.TICKETS,
            state=HostWork.State.RUNNING,
            host=host,
            claimed_at=timezone.now(),
            lease_expires_at=timezone.now() + timedelta(minutes=10),
        )

    def test_the_run_is_claimed_on_the_ids_as_stored_and_gated_on_the_openrouter_key(self):
        cfg = api._harness_config(self.project)
        self.assertEqual(
            (cfg['worker_model'], cfg['review_model'], cfg['agent_models']['bughunter']),
            (GATEWAY, FREE, GATEWAY),
        )
        self.assertEqual(api._harness_providers(self.project), {'openrouter'})
        self.assertEqual(api._ticket_refusal(self.project), '')
        for held, ok in (({'google': 'AIza-other-vendor'}, False), ({'openrouter': 'sk-or'}, True)):
            hold(self.project, **held)
            project = Project.objects.get(pk=self.project.pk)
            status = api._credential_status_out(project)
            self.assertIs(api._provider_credential_ok(project, status, 'openrouter'), ok)

    def test_a_runner_on_its_own_is_handed_the_projects_openrouter_key(self):
        hold(self.project, openrouter='sk-or-held')
        body = self.claim().json()
        self.assertEqual(body['provider_keys'], {'openrouter': 'sk-or-held'})
        self.assertEqual(body['llm_base_urls'], {})

    def test_a_runner_under_a_box_is_handed_a_job_token_and_the_relay_never_the_key(self):
        hold(self.project, openrouter='sk-or-held')
        work = self.boxed()
        got = self.claim()
        body = got.json()
        self.assertNotIn('sk-or-held', got.content.decode())
        self.assertTrue(body['provider_keys']['openrouter'].startswith('vjt_'))
        self.assertEqual(set(body['provider_keys']), {'openrouter'})
        self.assertEqual(
            body['llm_base_urls']['openrouter'], 'https://varic.test/llm/openrouter/v1'
        )
        row = JobLlmToken.objects.get()
        self.assertEqual((row.host_work_id, row.vendors), (work.id, ['openrouter']))

    def test_a_project_with_no_openrouter_key_is_handed_none(self):
        hold(self.project, google='AIza-other-vendor')
        self.assertNotIn('openrouter', self.claim().json()['provider_keys'])
        self.boxed()
        body = self.claim().json()
        self.assertEqual(set(body['provider_keys']), {'google'})
        self.assertEqual(JobLlmToken.objects.get().vendors, ['google'])
