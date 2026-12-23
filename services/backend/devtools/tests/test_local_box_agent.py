"""The box agent on this computer has a token and checks in. It is still not a server.

Until setup ran here, "This computer" had no token, no work kinds and never called. Every
place that leaned on that is pinned below for a box that now polls every few seconds:

  * its token comes only from `POST /host/local-box/` (the app's own token), a new mint
    kills the old one and ends what the old agent held;
  * a check-in never moves the workspace onto boxes, and it is never the default box;
  * it is handed setup for its own projects and nothing else -- no ticket or scan unit,
    no copy or purge, no other project's or other workspace's work;
  * it is not in any list a person manages servers from, and cannot be removed like one.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_local_box_agent
    infra/scripts/backend_tests.sh devtools.tests.test_local_box_agent
"""

from datetime import timedelta
from unittest import skipIf, skipUnless
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from .. import boxes, host_work, local_box
from ..factories import attach_box, give_anthropic, give_github, mkproject
from ..models import (
    HostWork,
    Project,
    ProjectSetupRecipe,
    RunnerToken,
    WorkerHost,
    Workspace,
)

URL = '/api/devtools/host/local-box/'
APP_TOKEN = getattr(settings, 'VARIC_HOST_TOKEN', '')
NEXT = '/api/devtools/host/next-work/'
HEALTHY = {'isolation': {'ok': True}, 'host_protocol': 2, 'agent_version': '1.0.0'}


class _Here(TestCase):
    """One project on this computer with a live agent, and a cloud project on a server box
    in the same workspace."""

    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw', is_staff=True)
        self.client.force_login(self.user)
        self.local = mkproject(owner=self.user, name='Mine')
        give_anthropic(self.local, validated=True)
        Project.objects.filter(pk=self.local.pk).update(model_access='api_key')
        self.local.refresh_from_db()
        self.here = local_box.attach(self.local, '/Users/me/code/mine')
        self.bearer = local_box.mint_local_token(self.here)
        self.here.refresh_from_db()
        self.cloud = mkproject(owner=self.user, name='Cloud', github_repo='o/cloud')
        give_anthropic(self.cloud, validated=True)
        give_github(self.cloud, validated=True)
        self.server = attach_box(self.cloud, name='web-01', work_kinds=list(boxes.AUTO_KINDS))
        self.workspace = self.local.workspace

    def call(self, method, path, bearer=None, body=None):
        send = getattr(self.client_class(), method)
        kwargs = {'HTTP_AUTHORIZATION': f'Bearer {bearer or self.bearer}'}
        if body is not None:
            kwargs.update(data=body, content_type='application/json')
        return send(path, **kwargs)

    def claim(self, bearer=None, kinds='setup', protocol=2):
        return self.call('get', f'{NEXT}?kinds={kinds}&protocol={protocol}', bearer)


@tag('desktop')
@skipUnless(APP_TOKEN, 'desktop profile only: hosted has no VARIC_HOST_TOKEN')
class TheAppMintsItsToken(_Here):
    def mint(self, client=None, live=(), **headers):
        headers = headers or {'HTTP_X_VARIC_HOST_TOKEN': APP_TOKEN}
        return (client or self.client_class()).post(
            URL, {'live': list(live)}, 'application/json', **headers
        )

    def test_one_row_per_box_with_a_token_that_opens_the_box_routes(self):
        res = self.mint()
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res['Cache-Control'], 'no-store')
        (row,) = res.json()
        self.assertEqual(set(row), {'box_id', 'token'})
        self.assertEqual(row['box_id'], self.here.id)
        self.assertEqual(self.claim(row['token']).status_code, 204)
        self.here.refresh_from_db()
        self.assertEqual(self.here.work_kinds, local_box.LOCAL_KINDS)
        # Nothing an admin could read it back from, and nothing an older token still opens.
        self.assertEqual((self.here.token_prefix, self.here.previous_token_hash), ('', None))
        self.assertNotIn(row['token'], str(WorkerHost.objects.filter(pk=self.here.pk).values()))

    def test_a_new_mint_kills_the_old_token_even_for_a_run_in_flight(self):
        first = self.mint().json()[0]['token']
        work = host_work.enqueue(self.local)
        self.assertEqual(self.claim(first).json()['work_id'], work.id)
        second = self.mint().json()[0]['token']
        self.assertEqual(self.claim(first).status_code, 401)
        late = self.call(
            'post', f'/api/devtools/host/work/{work.id}/progress/', first, {'seq': 1, 'frames': []}
        )
        self.assertEqual(late.status_code, 401)
        self.assertEqual(self.claim(second).status_code, 204)

    def test_a_box_named_live_keeps_its_token_and_its_work_while_a_new_workspace_gets_one(self):
        first = self.mint().json()[0]['token']
        work = host_work.enqueue(self.local)
        self.assertEqual(self.claim(first).json()['work_id'], work.id)
        second = Workspace.objects.create(name='Second', slug='second')
        (row,) = self.mint(live=[self.here.id]).json()
        self.assertEqual(
            row['box_id'], WorkerHost.objects.get(workspace=second, this_computer=True).id
        )
        work.refresh_from_db()
        self.assertEqual(work.state, 'running')
        self.assertEqual(self.claim(first).status_code, 204)
        self.assertEqual(self.claim(row['token']).status_code, 204)

    def test_only_the_apps_own_token_opens_it_and_a_server_box_gets_no_row(self):
        for headers in (
            {'HTTP_X_UNRELATED': '1'},
            {'HTTP_X_VARIC_HOST_TOKEN': APP_TOKEN[:-1]},
            {'HTTP_X_VARIC_HOST_TOKEN': 'tökén'},
            {'HTTP_AUTHORIZATION': f'Bearer {APP_TOKEN}'},
            {'HTTP_AUTHORIZATION': f'Bearer {self.bearer}'},
        ):
            for client in (self.client, self.client_class()):
                res = self.mint(client, **headers)
                self.assertEqual(res.status_code, 403)
                self.assertNotIn('token', res.content.decode())
        self.assertEqual(self.claim().status_code, 204)  # a refused ask minted nothing
        self.assertEqual([r['box_id'] for r in self.mint().json()], [self.here.id])
        self.assertEqual(self.client_class().get(URL).status_code, 405)


@skipIf(APP_TOKEN, 'hosted profile only')
class NoSuchRouteOnHosted(TestCase):
    def test_the_path_does_not_exist(self):
        res = self.client.post(URL, HTTP_X_VARIC_HOST_TOKEN='x' * 64)
        self.assertEqual(res.status_code, 404)


@tag('desktop')
class TheMint(_Here):
    def test_it_ends_what_the_last_agent_held_so_the_run_slot_is_free_now(self):
        work = host_work.enqueue(self.local)
        self.assertEqual(self.claim().json()['work_id'], work.id)
        row = ProjectSetupRecipe.objects.get(project=self.local)
        self.assertEqual(row.run_state, 'running')
        local_box.mint_local_token(self.here)
        work.refresh_from_db()
        row.refresh_from_db()
        self.assertEqual((work.state, work.error_kind), ('failed', 'host_lost'))
        self.assertEqual(row.run_state, 'failed')
        from .. import setup_store

        self.assertTrue(setup_store.claim(self.local))

    def test_a_boot_ends_them_too_and_leaves_a_server_boxes_work_alone(self):
        mine = host_work.enqueue(self.local)
        theirs = host_work.enqueue(self.cloud)
        self.claim()
        self.claim(self.server.bearer)
        self.assertEqual(local_box.release_abandoned_work(timezone.now())['setups'], 1)
        mine.refresh_from_db()
        theirs.refresh_from_db()
        self.assertEqual((mine.state, theirs.state), ('failed', 'running'))

    def test_a_server_box_is_never_given_a_token_this_way(self):
        with self.assertRaises(ValueError):
            local_box.mint_local_token(self.server)


@tag('desktop')
@override_settings(VARIC_BOX_EXECUTION=True)
class ACheckInChangesNothing(_Here):
    def check_in(self, bearer=None):
        res = self.call('post', '/api/devtools/host/observed/', bearer, HEALTHY)
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def runs_on(self):
        return Workspace.objects.get(pk=self.workspace.pk).runs_on

    def test_a_healthy_check_in_never_moves_the_workspace_onto_boxes(self):
        token = RunnerToken.objects.create(project=self.cloud).token
        for _ in range(3):
            self.assertEqual(self.check_in()['work_kinds'], local_box.LOCAL_KINDS)
        self.assertEqual(self.runs_on(), 'fleet')
        self.assertEqual(RunnerToken.objects.get(project=self.cloud).token, token)
        # The control: the same check-in from a server does move it.
        self.check_in(self.server.bearer)
        self.assertEqual(self.runs_on(), 'box')

    def test_it_is_never_the_default_box_however_alive_it_looks(self):
        self.check_in()
        Workspace.objects.filter(pk=self.workspace.pk).update(default_box=None)
        WorkerHost.objects.filter(pk=self.server.pk).update(enabled=False)
        boxes.box_arrived(self.here.id)
        boxes.repoint_default(self.workspace)
        self.assertIsNone(Workspace.objects.get(pk=self.workspace.pk).default_box_id)
        picked = boxes.ensure_workspace_box(self.workspace)
        self.assertFalse(picked.this_computer)

    def test_it_is_never_handed_a_ticket_unit_even_on_a_box_workspace(self):
        Workspace.objects.filter(pk=self.workspace.pk).update(runs_on='box')
        WorkerHost.objects.filter(pk=self.here.pk).update(
            work_kinds=['setup', 'tickets', 'rulebook_scan']
        )
        # Whatever the ticket table says: the project's own runner claims its tickets.
        with patch('devtools.ticket_claimability.tickets_claimable', return_value=True):
            res = self.claim(kinds='setup,tickets,rulebook_scan')
            self.assertEqual(res.status_code, 204, res.content)
            self.assertFalse(HostWork.objects.filter(project=self.local).exists())
            # The control: a server box on the same workspace is handed one.
            self.assertEqual(self.claim(self.server.bearer, 'tickets').json()['kind'], 'tickets')

    def test_its_stamp_is_fresh_to_ten_seconds_and_a_minute_of_silence_is_gone(self):
        old = timezone.now() - timedelta(seconds=30)
        WorkerHost.objects.filter(pk=self.here.pk).update(last_seen_at=old)
        WorkerHost.objects.filter(pk=self.server.pk).update(last_seen_at=old)
        self.claim()
        self.claim(self.server.bearer)
        self.here.refresh_from_db()
        self.server.refresh_from_db()
        self.assertGreater(self.here.last_seen_at, old)
        self.assertEqual(self.server.last_seen_at, old)  # a server keeps its five minutes
        stale = timezone.now() - timedelta(minutes=2)
        WorkerHost.objects.filter(pk__in=[self.here.pk, self.server.pk]).update(last_seen_at=stale)
        self.local.box.refresh_from_db()
        self.cloud.box.refresh_from_db()
        self.assertFalse(host_work.live_host_exists(self.local, 'setup'))
        self.assertTrue(host_work.live_host_exists(self.cloud, 'setup'))


@tag('desktop')
class ItTakesOnlyItsOwnSetup(_Here):
    def test_setup_for_its_own_project_and_nothing_of_anyone_elses(self):
        other = User.objects.create_user('other', 'other@example.com', 'pw')
        foreign = mkproject(owner=other, name='Theirs', github_repo='o/t')
        give_anthropic(foreign)
        attach_box(foreign, name='their-box')
        for project in (self.cloud, foreign):
            host_work.enqueue(project)
        self.assertEqual(self.claim().status_code, 204)
        mine = host_work.enqueue(self.local)
        claimed = self.claim().json()
        self.assertEqual((claimed['work_id'], claimed['project_id']), (mine.id, self.local.id))
        # And the server box in the same workspace is not handed the local project's.
        host_work.finish(mine, state='failed', reason='x')
        again = host_work.enqueue(self.local)
        self.assertNotEqual(self.claim(self.server.bearer).json()['work_id'], again.id)

    def test_a_nearly_full_laptop_still_gets_its_setup_and_a_nearly_full_server_does_not(self):
        # The box agent on this computer keeps its own (much lower) floor.
        now = timezone.now()
        WorkerHost.objects.filter(pk__in=[self.here.pk, self.server.pk]).update(
            observed_at=now, disk_free_gb=3
        )
        mine, theirs = host_work.enqueue(self.local), host_work.enqueue(self.cloud)
        self.assertEqual(self.claim().json()['work_id'], mine.id)
        self.assertEqual(self.claim(self.server.bearer).status_code, 204)
        theirs.refresh_from_db()
        self.assertEqual(theirs.state, 'queued')

    def test_a_project_that_stopped_running_here_is_not_served(self):
        work = host_work.enqueue(self.local)
        Project.objects.filter(pk=self.local.pk).update(box=None)
        self.assertEqual(self.claim().status_code, 204)
        work.refresh_from_db()
        self.assertEqual(work.state, 'queued')

    def test_no_copy_or_cleanup_is_ever_claimed_by_it(self):
        # `enqueue` refuses to pin one to it; a row put there by hand is still not served.
        HostWork.objects.create(
            project=self.local, workspace=self.workspace, kind='purge', pinned_to=self.here
        )
        self.assertEqual(self.claim(kinds='setup,clone,purge').status_code, 204)
        with self.assertRaises(ValueError):
            host_work.enqueue(self.local, kind='clone', pinned_to=self.here)


@tag('desktop')
class NoScreenTreatsItAsAServer(_Here):
    @override_settings(BOX_RPC_TRANSPORT='inproc')  # the desktop app's Boxes page
    def test_boxes_names_it_as_this_computer_and_no_server_list_holds_it(self):
        base = f'/api/devtools/workspaces/{self.workspace.id}'
        listed = self.client.get(f'{base}/boxes/').json()
        self.assertEqual(
            [(b['id'], b['this_computer']) for b in listed],
            [(self.here.id, True), (self.server.id, False)],
        )
        self.assertEqual([w['id'] for w in self.client.get('/api/devtools/workers/').json()],
                         [self.server.id])  # fmt: skip
        picker = self.client.get(f'/api/devtools/projects/{self.cloud.id}/move-box/').json()
        self.assertEqual([b['id'] for b in picker['boxes']], [self.server.id])

    def test_it_has_no_install_command_and_cannot_be_removed_or_made_default(self):
        base = f'/api/devtools/workspaces/{self.workspace.id}'
        asks = (
            ('post', f'{base}/boxes/{self.here.id}/install-command/', None),
            ('post', f'{base}/boxes/{self.here.id}/install-command/?fresh=true', None),
            ('put', f'{base}/default-box/', {'box_id': self.here.id}),
            ('delete', f'{base}/boxes/{self.here.id}/', None),
        )
        for method, path, body in asks:
            res = getattr(self.client, method)(path, body, content_type='application/json')
            self.assertEqual(res.status_code, 409, (path, res.content))
            self.assertEqual(res.json()['detail'], boxes.NOT_A_SERVER)
            self.assertNotIn('vbh_', res.content.decode())
        # Still there, token intact, still the local project's box.
        self.assertEqual(self.claim().status_code, 204)

    def test_the_ops_console_fleet_does_not_count_it(self):
        from opsconsole.boxes import list_boxes

        class Req:
            user = self.user

        self.assertEqual([b.id for b in list_boxes(Req()).boxes], [self.server.id])
