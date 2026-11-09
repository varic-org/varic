"""Setup for a project on this computer: the same five routes, the box agent as its box.

* the claim hands the agent the folder and says which Claude credential it will get; the
  credential itself comes only from the per-unit route, only to this computer's agent,
  is resolved when asked and is kept on no row;
* a server box asking for the same unit gets nothing, and a server box's own unit never
  carries a folder or a subscription token;
* a project with no credential for what it chose waits by name and starts when it has one;
* capture, status, forget and the checklist say what is true on this machine; replay
  stays refused; the hosted twin keeps every answer.

  infra/scripts/backend_tests_sqlite.sh devtools.tests.test_local_setup
  infra/scripts/backend_tests.sh devtools.tests.test_local_setup
"""

import json
import os
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from credentials_core import ANTHROPIC, ANTHROPIC_SUBSCRIPTION

from .. import host_work, local_box, readiness, setup_follow
from ..credresolve import write_secret
from ..factories import attach_box, give_anthropic, give_github, mkproject
from ..models import HostWork, Project, ProjectSetupRecipe, WorkerHost

OAUTH = 'sk-ant-oat-FAKE-local-setup-token'
KEY = 'sk-ant-api-FAKE-local-setup-key'
FOLDER = '/Users/me/code/mine'
CAGE_OFF = patch.dict(os.environ, {'VARIC_SETUP_CAGE_ENABLED': '0'})


@override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class _Here(TestCase):
    access = 'subscription'

    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)
        self.local = mkproject(
            owner=self.user, name='Mine', execution_mode='local', model_access=self.access
        )
        self.here = local_box.attach(self.local, FOLDER)
        self.bearer = local_box.mint_local_token(self.here)
        self.seen()

    def seen(self, ago=0):
        WorkerHost.objects.filter(pk=self.here.pk).update(
            last_seen_at=timezone.now() - timedelta(seconds=ago)
        )
        self.local.box.refresh_from_db()

    def store_token(self):
        write_secret(self.local, ANTHROPIC, OAUTH, kind=ANTHROPIC_SUBSCRIPTION)

    def box(self, method, path, bearer=None, body=None):
        kwargs = {'HTTP_AUTHORIZATION': f'Bearer {bearer or self.bearer}'}
        if body is not None:
            kwargs.update(data=body, content_type='application/json')
        return getattr(self.client_class(), method)(f'/api/devtools/host/{path}', **kwargs)

    def claim(self, bearer=None):
        return self.box('get', 'next-work/?kinds=setup&protocol=2', bearer)

    def setup(self, verb, body=None, project=None):
        path = f'/api/devtools/setup/{verb}/?project_id={(project or self.local).id}'
        if verb == 'status':
            return self.client.get(path)
        return self.client.post(path, body or {}, content_type='application/json')


@tag('desktop')
class TheCredentialIsHandedToThisComputerOnly(_Here):
    def test_a_subscription_project_gets_its_token_and_no_api_key(self):
        self.store_token()
        give_anthropic(self.local, KEY)  # stored too, and not what this project spends
        work = host_work.enqueue(self.local)
        claimed = self.claim().json()
        self.assertEqual((claimed['repo_path'], claimed['auth_mode']), (FOLDER, 'subscription'))
        # No secret rides the claim.
        self.assertNotIn(OAUTH, json.dumps(claimed))
        res = self.box('get', f'work/{work.id}/credential/')
        self.assertEqual(res['Cache-Control'], 'no-store')
        cred = res.json()
        self.assertEqual(
            (cred['auth_mode'], cred['oauth_token'], cred['anthropic_key'], cred['repo_path']),
            ('subscription', OAUTH, '', FOLDER),
        )
        # Direct, not through the proxy, and nothing it does not need.
        self.assertEqual((cred['llm_token'], cred['llm_base_urls'], cred['github_token']),
                         ('', {}, ''))  # fmt: skip

    def test_the_secret_is_on_no_row(self):
        self.store_token()
        work = host_work.enqueue(self.local)
        self.claim()
        self.box('get', f'work/{work.id}/credential/')
        self.box('post', f'work/{work.id}/progress/', body={'seq': 1, 'frames': [{'event': 'x'}]})
        rows = list(HostWork.objects.filter(pk=work.pk).values())
        rows += list(ProjectSetupRecipe.objects.filter(project=self.local).values())
        rows += list(WorkerHost.objects.filter(pk=self.here.pk).values())
        self.assertNotIn(OAUTH, json.dumps(rows, default=str))

    def test_a_server_box_asking_for_the_same_unit_gets_nothing(self):
        self.store_token()
        cloud = mkproject(owner=self.user, name='C', github_repo='o/c', execution_mode='cloud')
        server = attach_box(cloud, name='web-01')
        work = host_work.enqueue(self.local)
        self.claim()
        for path in (f'work/{work.id}/credential/', f'work/{work.id}/runner-token/'):
            res = self.box('get', path, server.bearer)
            self.assertEqual(res.status_code, 409)
            for leak in (OAUTH, FOLDER, 'oauth_token', 'repo_path'):
                self.assertNotIn(leak, res.content.decode())

    def test_a_server_boxs_own_unit_never_carries_a_folder_or_a_token(self):
        # Even for a project that chose its subscription and has a token stored.
        cloud = mkproject(
            owner=self.user,
            name='C',
            github_repo='o/c',
            execution_mode='cloud',
            model_access='subscription',
        )
        give_anthropic(cloud, KEY)
        give_github(cloud)
        write_secret(cloud, ANTHROPIC, OAUTH, kind=ANTHROPIC_SUBSCRIPTION)
        server = attach_box(cloud, name='web-01')
        local_box.attach(cloud, FOLDER)  # an edge with a path, by whatever accident
        Project.objects.filter(pk=cloud.pk).update(box=server)
        work = host_work.enqueue(cloud)
        claimed = self.claim(server.bearer).json()
        self.assertEqual((claimed['repo_path'], claimed['auth_mode']), ('', 'api_key'))
        with override_settings(VARIC_BOX_LLM_PROXY=False):
            cred = self.box('get', f'work/{work.id}/credential/', server.bearer).json()
        self.assertEqual((cred['oauth_token'], cred['repo_path'], cred['auth_mode']),
                         ('', '', 'api_key'))  # fmt: skip
        self.assertEqual(cred['anthropic_key'], KEY)

    def test_the_credential_is_resolved_when_asked_not_when_claimed(self):
        self.store_token()
        work = host_work.enqueue(self.local)
        self.claim()
        write_secret(self.local, ANTHROPIC, OAUTH + '-new', kind=ANTHROPIC_SUBSCRIPTION)
        cred = self.box('get', f'work/{work.id}/credential/').json()
        self.assertEqual(cred['oauth_token'], OAUTH + '-new')


@tag('desktop')
class AnApiKeyProject(_Here):
    access = 'api_key'

    def test_it_gets_its_key_and_no_token(self):
        give_anthropic(self.local, KEY)
        self.store_token()  # stored too, and not what this project spends
        work = host_work.enqueue(self.local)
        self.assertEqual(self.claim().json()['auth_mode'], 'api_key')
        cred = self.box('get', f'work/{work.id}/credential/').json()
        self.assertEqual((cred['auth_mode'], cred['anthropic_key'], cred['oauth_token']),
                         ('api_key', KEY, ''))  # fmt: skip


@tag('desktop')
class NothingStartsWithoutTheCredentialItChose(_Here):
    def test_a_subscription_project_with_no_token_waits_by_name_then_starts(self):
        give_anthropic(self.local, KEY)  # a key it did not choose must not start it
        work = host_work.enqueue(self.local)
        self.assertEqual(self.claim().status_code, 204)
        work.refresh_from_db()
        self.assertEqual((work.state, work.error_kind), ('queued', 'no_credential'))
        self.assertEqual(work.reason, local_box.NO_CREDENTIAL)
        step = readiness.readiness(self.local)['steps'][3]
        self.assertEqual((step['state'], step['reason']), ('queued', local_box.NO_CREDENTIAL))
        self.store_token()
        self.assertEqual(self.claim().json()['work_id'], work.id)


@tag('desktop')
class TheFiveRoutes(_Here):
    def setUp(self):
        super().setUp()
        self.store_token()

    def test_a_press_starts_a_run_with_no_github_and_whatever_the_cage_flag_says(self):
        frames = iter([setup_follow.sse({'kind': 'event', 'event': 'still_working'})])
        with CAGE_OFF, patch('devtools.setup_follow.watch', return_value=frames) as watch:
            res = self.setup('capture')
            self.assertEqual(res.status_code, 200, getattr(res, 'content', b''))
            self.assertEqual(res['Content-Type'], 'text/event-stream')
            self.assertIn('still_working', b''.join(res.streaming_content).decode())
        work = setup_follow.active_unit(self.local)
        watch.assert_called_once_with(work.id)
        self.assertEqual(self.claim().json()['work_id'], work.id)
        # A second press while it runs is the one refusal a run here shares with a cloud one.
        self.assertEqual(self.setup('capture').status_code, 400)

    def test_with_no_agent_running_it_waits_and_says_whose_move_it_is(self):
        self.seen(ago=120)
        res = self.setup('capture')
        self.assertEqual(res.status_code, 202)
        self.assertEqual(res.json()['reason'], local_box.AGENT_DOWN)
        self.assertNotIn('box is connected', res.content.decode())
        step = readiness.readiness(self.local)['steps'][3]
        self.assertEqual((step['state'], step['reason']), ('queued', local_box.AGENT_DOWN))
        # The sweeper keeps the same sentence, and the agent coming back clears it.
        host_work.reclaim()
        work = setup_follow.active_unit(self.local)
        self.assertEqual(work.reason, local_box.AGENT_DOWN)
        self.seen()
        host_work.reclaim()
        work.refresh_from_db()
        self.assertEqual((work.error_kind, work.reason), ('', ''))

    def test_status_says_this_machine_and_offers_no_replay(self):
        with CAGE_OFF:
            status = self.setup('status').json()
        self.assertTrue(status['supported'])
        self.assertNotIn('reason', status)
        self.assertEqual(
            (status['where'], status['sandboxed'], status['replayable'], status['runbook_path']),
            ({'where': 'this machine'}, False, False, ''),
        )
        self.assertTrue(status['can_stop'])

    def test_replay_is_refused_in_a_sentence_about_this_computer(self):
        res = self.setup('run')
        self.assertEqual((res.status_code, res.json()['detail']), (400, local_box.NO_REPLAY))

    def test_forget_does_not_talk_about_a_sandbox(self):
        ProjectSetupRecipe.objects.create(project=self.local, runbook='# run', plan={})
        note = self.setup('forget').json()['note']
        self.assertEqual(note, local_box.FORGOT)
        self.assertNotIn('sandbox', note)

    def test_stop_ends_a_run_whose_agent_went_quiet_without_waiting_out_the_lease(self):
        work = host_work.enqueue(self.local)
        self.claim()
        HostWork.objects.filter(pk=work.pk).update(
            lease_expires_at=timezone.now() + timedelta(seconds=host_work.LEASE_S - 90)
        )
        self.assertEqual(setup_follow.stop(self.local), setup_follow.BOX_LOST)
        work.refresh_from_db()
        self.assertEqual(work.state, 'failed')

    def test_the_checklist_step_follows_the_run(self):
        def step():
            return readiness.readiness(self.local)['steps'][3]

        self.assertEqual((step()['state'], step()['detail']),
                         ('blocked', 'Needs the project folder first'))  # fmt: skip
        gone = patch('devtools.local_box.folder_problem', return_value='')
        gone.start()
        self.addCleanup(gone.stop)
        self.assertEqual((step()['state'], step()['action']), ('todo', 'start_setup'))
        work = host_work.enqueue(self.local)
        self.claim()
        self.assertEqual((step()['state'], step()['detail']),
                         ('running', 'Reading the folder · just started'))  # fmt: skip
        host_work.finish(work, state='failed', reason='x')
        from .. import setup_store

        setup_store.release(self.local, state='failed', reason='The app did not answer.')
        self.assertEqual((step()['state'], step()['action']), ('failed', 'retry_setup'))
        ProjectSetupRecipe.objects.filter(project=self.local).update(
            runbook='# run', verified_status='ok'
        )
        self.assertEqual(step()['state'], 'done')


@tag('desktop')
class TheHostedTwinKeepsItsAnswers(_Here):
    def setUp(self):
        super().setUp()
        self.twin = mkproject(owner=self.user, name='Twin', execution_mode='local')

    def test_capture_still_asks_for_its_repo_and_the_cage_flag_still_rules(self):
        res = self.setup('capture', project=self.twin)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()['detail'], 'This project has no connected GitHub repo to boot from.')  # fmt: skip
        with CAGE_OFF:
            status = self.setup('status', project=self.twin).json()
            pressed = self.setup('capture', project=self.twin)
        self.assertEqual((status['supported'], status['sandboxed']), (False, True))
        self.assertEqual(status['where'], {'where': 'cage'})
        self.assertIn('sandbox switched off', pressed.json()['detail'])

    def test_a_queued_press_still_names_a_box_and_forget_still_names_the_sandbox(self):
        cloud = mkproject(owner=self.user, name='C', github_repo='o/c', execution_mode='cloud')
        give_github(cloud, validated=True)
        attach_box(cloud, name='web-01')
        res = self.setup('capture', project=cloud)
        self.assertEqual((res.status_code, res.json()['reason']), (202, host_work.NO_HOST))
        ProjectSetupRecipe.objects.update_or_create(project=cloud, defaults={'runbook': '# r'})
        self.assertIn('sandbox', self.setup('forget', project=cloud).json()['note'])
        self.assertIn('cloud project', self.setup('run', project=cloud).json()['detail'])
