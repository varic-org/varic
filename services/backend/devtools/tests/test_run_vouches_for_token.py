"""A run is the only check a Claude subscription token ever gets -- so a run stamps it.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_run_vouches_for_token

Nothing can ask the vendor about a subscription token, so on a project that runs on this
computer the saved token read "Saved -- no check for this one" for ever, after the dialog had
promised "checked on the first run". Pinned:

  * a job that completes, and a rulebook scan that completes, stamp the token WORKING; the
    credential status and the Integrations row (`ConnectionRow.state`) both say so;
  * a job that failed with the runner's credential-refused message stamps it REJECTED with
    a sentence -- and the project can still run (a later success clears it);
  * any other failure, a run on another vendor's model, and a token saved after the run was
    claimed change nothing;
  * saving a new token forgets what the last run said about the old one;
  * the two message prefixes are the ones the runner's own classifier writes;
  * hosted semantics are untouched: an API key's stamps are never written from a run, and a
    project that does not run here is never stamped.
"""

import json
from datetime import timedelta

from django.test import tag
from django.utils import timezone

from agentbuilder.models import Connection

from .. import api, local_box
from ..api import core_token_run
from ..credresolve import write_secret
from ..factories import project_connections
from ..models import DevToolsTicket, Project, ProjectRulebook, Run, RunJob, RunnerToken
from .test_runs_here import TOKEN, _Base

CLAUDE, GPT = 'claude-sonnet-4-6', 'gpt-5.6-sol'
REFUSED_401 = 'Anthropic rejected the API key (401) — fix the key in project settings. CLI said: x'


class _Here(_Base):
    def setUp(self):
        super().setUp()
        self.project = self.local_project()
        local_box.attach(self.project, '/nonexistent/never-read')
        self.store_subscription(self.project)
        self.token = RunnerToken.objects.get_or_create(project=self.project)[0].token
        self.n = 0

    def job(self, project=None, model=CLAUDE, claimed=None):
        project = project or self.project
        self.n += 1
        run = Run.objects.create(
            owner=self.user,
            project=project,
            status=Run.Status.RUNNING,
            harness_config={'worker_model': model},
        )
        ticket = DevToolsTicket.objects.create(
            id=f'T-{self.n}',
            project=project,
            owner=self.user,
            status='in_progress',
            what_to_do='do',
            acceptance_criteria='ac',
        )
        return RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=self.user,
            project=project,
            status=RunJob.Status.RUNNING,
            claimed_at=claimed or timezone.now(),
        )

    def complete(self, job, token=None, **payload):
        res = self.client.post(
            f'/api/devtools/runner/jobs/{job.id}/complete/',
            data=json.dumps(payload),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {token or self.token}',
        )
        self.assertEqual(res.status_code, 200, res.content)

    def status(self, project=None):
        return self.get(project or self.project, 'credentials/').json()

    def row(self, project=None):
        """The Integrations screen's Claude row, as served."""
        project = project or self.project
        rows = self.client.get(f'/api/agent/workflow/connections/?project_id={project.id}').json()
        return next(r for r in rows if r['integration'] == 'anthropic')


@tag('desktop')
class ARunVouchesForTheToken(_Here):
    def test_before_any_run_nothing_has_checked_it(self):
        self.assertIsNone(self.status()['anthropic_validated_at'])
        self.assertEqual(self.row()['state'], 'stored')

    def test_a_completed_job_stamps_it_working(self):
        self.complete(self.job(), status='done')
        status = self.status()
        self.assertTrue(status['anthropic_validated_at'])
        self.assertEqual(status['last_validation_error'], '')
        row = self.row()
        self.assertEqual(row['state'], 'valid')
        self.assertEqual(row['public_config']['validated_at'], status['anthropic_validated_at'])
        self.assertNotIn(TOKEN, json.dumps([status, row]))

    def test_a_completed_scan_stamps_it_working(self):
        ProjectRulebook.objects.update_or_create(
            project=self.project,
            defaults={
                'scan_state': 'scanning',
                'scan_id': 'scan-1',
                'scan_started_at': timezone.now(),
            },
        )
        res = self.client.post(
            '/api/devtools/runner/scan-result/',
            data=json.dumps({'scan_id': 'scan-1', 'ok': True, 'system_md': '# Rules\n- one\n'}),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.row()['state'], 'valid')

    def test_a_job_the_vendor_refused_marks_it_with_a_sentence_and_the_project_still_runs(self):
        self.complete(self.job(), status='failed', error_kind='infra', error_message=REFUSED_401)
        status = self.status()
        self.assertIsNone(status['anthropic_validated_at'])
        self.assertEqual(status['last_validation_error'], core_token_run.TOKEN_REFUSED)
        row = self.row()
        self.assertEqual(row['state'], 'invalid')
        self.assertEqual(row['public_config']['validation_error'], core_token_run.TOKEN_REFUSED)
        # The gate asks whether a token is stored, not what the last run said: one wrong
        # diagnosis must not lock the project until a token is pasted again.
        self.assertTrue(api._credentials_valid(self.project))
        self.complete(self.job(), status='done')
        self.assertEqual(self.row()['state'], 'valid')
        self.assertEqual(self.status()['last_validation_error'], '')

    def test_any_other_failure_says_nothing_about_the_token(self):
        for kind, message in (
            ('infra', 'Claude CLI run failed (HTTP 529): overloaded'),
            ('infra', "Could not create worktree: fatal: '/tmp/x' already exists"),
            ('agent', 'no changes produced'),
            ('agent', REFUSED_401),
            ('', ''),
        ):
            self.complete(self.job(), status='failed', error_kind=kind, error_message=message)
            self.assertEqual(self.row()['state'], 'stored', (kind, message))
        self.complete(self.job(), status='done')
        self.complete(self.job(), status='failed', error_kind='infra', error_message='disk full')
        self.assertEqual(self.row()['state'], 'valid')

    def test_a_run_on_another_vendors_model_never_used_it(self):
        # An id no catalog names is no vendor's either -- least of all Claude's.
        for model in (GPT, 'my-own-model-7b'):
            self.complete(self.job(model=model), status='done')
            self.complete(
                self.job(model=model),
                status='failed',
                error_kind='infra',
                error_message=REFUSED_401,
            )
            self.assertEqual(self.row()['state'], 'stored', model)

    def test_a_token_saved_after_the_run_was_claimed_is_not_the_one_it_proved(self):
        job = self.job(claimed=timezone.now() - timedelta(minutes=5))
        project_connections(self.project).update(updated_at=timezone.now())
        self.complete(job, status='done')
        self.assertEqual(self.row()['state'], 'stored')

    def test_saving_a_new_token_forgets_what_the_last_run_said(self):
        self.complete(self.job(), status='failed', error_kind='infra', error_message=REFUSED_401)
        self.assertEqual(self.row()['state'], 'invalid')
        self.store_subscription(self.project)
        self.assertEqual(self.row()['state'], 'stored')
        self.assertEqual(self.status()['last_validation_error'], '')

    def test_the_prefixes_are_the_ones_the_runners_classifier_writes(self):
        from runner.runtime import claude

        explicit = json.dumps(
            {
                'type': 'result',
                'is_error': True,
                'api_error_status': 401,
                'result': 'Invalid bearer token',
            }
        )
        answered = json.dumps(
            {'type': 'result', 'is_error': False, 'result': 'Invalid API key · Please run /login'}
        )
        for lines in ([explicit], [answered]):
            kind, message = claude.classify_worker_result_event(lines)
            self.assertEqual(kind, 'infra', lines)
            self.assertTrue(message.startswith(core_token_run.RUN_AUTH_REFUSED), message)
        kind, message = claude.classify_result_event(
            [
                json.dumps(
                    {
                        'type': 'result',
                        'is_error': True,
                        'api_error_status': 529,
                        'result': 'overloaded',
                    }
                )
            ]
        )
        self.assertFalse(message.startswith(core_token_run.RUN_AUTH_REFUSED), message)


@tag('desktop')
class NothingElseIsStamped(_Here):
    def test_an_api_key_on_the_row_keeps_its_own_check(self):
        res = self.client.put(
            f'/api/devtools/projects/{self.project.id}/credentials/',
            {'anthropic_key': 'sk-ant-api03-FAKE'},
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        before = Connection.objects.get(project=self.project, integration='anthropic').public_config
        self.complete(self.job(), status='failed', error_kind='infra', error_message=REFUSED_401)
        self.complete(self.job(), status='done')
        after = Connection.objects.get(project=self.project, integration='anthropic').public_config
        # The key's stamps are the key's; what the runs said about the token sits beside them.
        own = (core_token_run.TOKEN_RUN_AT, core_token_run.TOKEN_RUN_ERROR)
        self.assertEqual({k: v for k, v in after.items() if k not in own}, before)
        self.assertTrue(after[core_token_run.TOKEN_RUN_AT])

    def test_a_token_that_worked_still_says_so_after_a_switch_to_a_key_and_back(self):
        self.complete(self.job(), status='done')
        worked_at = self.status()['subscription_validated_at']
        self.assertTrue(worked_at)
        url = f'/api/devtools/projects/{self.project.id}/'
        put = self.client.put(
            f'{url}credentials/', {'anthropic_key': 'sk-ant-api03-FAKE'}, 'application/json'
        )
        self.assertEqual(put.status_code, 200, put.content)
        for choice in ('api_key', 'subscription'):
            res = self.client.patch(url, {'model_access': choice}, 'application/json')
            self.assertEqual(res.status_code, 200, res.content)
            status = self.status()
            self.assertEqual(status['subscription_validated_at'], worked_at, choice)
            self.assertEqual(status['subscription_error'], '')
        # Only a new token forgets it.
        self.store_subscription(self.project)
        self.assertIsNone(self.status()['subscription_validated_at'])

    def test_a_refusal_is_the_tokens_own_too(self):
        self.complete(self.job(), status='failed', error_kind='infra', error_message=REFUSED_401)
        status = self.status()
        self.assertIsNone(status['subscription_validated_at'])
        self.assertEqual(status['subscription_error'], core_token_run.TOKEN_REFUSED)
        steps = {s['key']: s for s in self.get(self.project, 'readiness/').json()['steps']}
        self.assertEqual(
            [steps['credentials'][k] for k in ('state', 'title', 'detail')],
            [
                'todo',
                'Reconnect Claude',
                'Claude subscription · Claude did not accept this token on the last run',
            ],
        )
        self.complete(self.job(), status='done')
        steps = {s['key']: s for s in self.get(self.project, 'readiness/').json()['steps']}
        self.assertEqual(
            (steps['credentials']['state'], steps['credentials']['detail']),
            ('done', 'Claude subscription · Working'),
        )

    def test_a_project_on_an_api_key_is_not_stamped(self):
        Project.objects.filter(pk=self.project.pk).update(model_access=Project.ModelAccess.API_KEY)
        self.complete(self.job(), status='done')
        self.complete(self.job(), status='failed', error_kind='infra', error_message=REFUSED_401)
        self.assertEqual(Connection.objects.get(project=self.project).public_config, {})

    def test_a_local_project_that_does_not_run_here_is_not_stamped(self):
        twin = self.local_project(name='Twin')
        # Stored before a subscription was only for a project that runs here.
        write_secret(twin, 'anthropic', TOKEN, kind='anthropic_subscription')
        token = RunnerToken.objects.get_or_create(project=twin)[0].token
        self.complete(self.job(project=twin), token=token, status='done')
        self.complete(
            self.job(project=twin),
            token=token,
            status='failed',
            error_kind='infra',
            error_message=REFUSED_401,
        )
        self.assertEqual(Connection.objects.get(project=twin).public_config, {})
        self.assertIsNone(self.status(twin)['anthropic_validated_at'])
