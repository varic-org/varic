"""The boxes view: every workspace's boxes and the work queued for them, staff only.

* anonymous, non-staff and a box's own bearer token bounce off both routes;
* no box token -- plaintext or hash -- appears in either response;
* needs-attention names a box that never checked in, one gone offline, one low on disk, one
  that lost work in the last day, one whose agent is not its server's release (behind, ahead,
  or naming none), and work queued too long;
* the queue lists active units by default and filters by state.
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from core import release
from devtools.factories import attach_box, mint_host, mkproject, workspace_for
from devtools.models import HostWork, WorkerHost

from ..boxes import WAITING_ALERT_S

PATHS = ['/ops/boxes', '/ops/host-work']


class BoxesTestCase(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user('staffer', 's@x.com', 'pw', is_staff=True)
        self.owner = User.objects.create_user('owner', 'o@x.com', 'pw')
        self.project = mkproject(owner=self.owner, name='acme', github_repo='o/acme')
        now = timezone.now()
        self.box = attach_box(
            self.project,
            name='box-a',
            last_seen_at=now,
            observed_at=now,
            agent_version=release.version(),
            disk_free_gb=80,
            isolation={'ok': True},
        )

    def _boxes(self):
        self.client.force_login(self.staff)
        resp = self.client.get('/ops/boxes')
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()

    def _attention(self, subject):
        return {
            a['severity']: a['reason']
            for a in self._boxes()['needs_attention']
            if a['subject'] == subject
        }

    def _unit(self, **kw):
        kw.setdefault('project', self.project)
        kw.setdefault('workspace_id', self.project.workspace_id)
        return HostWork.objects.create(**kw)


class TestStaffOnly(BoxesTestCase):
    def test_anonymous_and_non_staff_are_refused(self):
        for path in PATHS:
            self.assertIn(self.client.get(path).status_code, (401, 403), path)
        self.client.force_login(self.owner)
        for path in PATHS:
            self.assertIn(self.client.get(path).status_code, (401, 403), path)

    def test_a_box_token_opens_nothing_here(self):
        for path in PATHS:
            resp = self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {self.box.bearer}')
            self.assertIn(resp.status_code, (401, 403), path)

    def test_the_token_never_appears(self):
        self._unit(host=self.box, state='running')
        self.client.force_login(self.staff)
        self.box.refresh_from_db()
        for path in PATHS:
            body = self.client.get(path).content.decode()
            self.assertNotIn(self.box.bearer, body, path)
            self.assertNotIn(self.box.token_hash, body, path)
            self.assertNotIn('token', body, path)


class TestBoxRows(BoxesTestCase):
    def test_a_healthy_box_is_listed_and_needs_nothing(self):
        body = self._boxes()
        row = body['boxes'][0]
        self.assertEqual(
            (row['name'], row['status'], row['status_label']), ('box-a', 'online', 'Online')
        )
        self.assertEqual(row['workspace_id'], self.project.workspace_id)
        self.assertEqual((row['project_count'], row['isolation_ok']), (1, True))
        self.assertEqual(body['needs_attention'], [])

    def test_running_and_queued_work_is_counted_on_its_box(self):
        self._unit(host=self.box, state='running', kind='tickets')
        self._unit(state='queued', kind='setup')
        row = self._boxes()['boxes'][0]
        self.assertEqual((row['running'], row['queued']), (1, 1))

    def test_a_purge_is_queued_on_the_box_it_is_pinned_to_not_the_projects_new_one(self):
        """Real box 2026-09-27: a purge waiting on the OLD box counted on the new one."""
        old = WorkerHost.objects.create(workspace_id=self.project.workspace_id, name='box-old')
        self._unit(state='queued', kind='purge', pinned_to=old)
        rows = {r['name']: r['queued'] for r in self._boxes()['boxes']}
        self.assertEqual(rows, {'box-a': 0, 'box-old': 1})
        self.client.force_login(self.staff)
        queue = self.client.get('/ops/host-work').json()
        self.assertEqual([u['box'] for u in queue], ['box-old'])


class TestNeedsAttention(BoxesTestCase):
    def test_a_box_that_never_checked_in(self):
        mint_host(self.project.workspace, name='fresh')
        self.assertIn('not checked in', self._attention('fresh')['waiting'])

    def test_a_box_gone_quiet_is_offline_since_its_freshest_stamp(self):
        # last_seen_at is coarsened; the box's own report is newer, and it is the one shown.
        now = timezone.now()
        WorkerHost.objects.filter(pk=self.box.pk).update(
            last_seen_at=now - timedelta(hours=1), observed_at=now - timedelta(minutes=40)
        )
        self.assertEqual(self._attention('box-a')['failed'], 'offline — last seen 40m ago')
        row = self._boxes()['boxes'][0]
        self.assertEqual(row['last_seen_at'], (now - timedelta(minutes=40)).isoformat())

    def test_low_disk(self):
        WorkerHost.objects.filter(pk=self.box.pk).update(disk_free_gb=3)
        self.assertIn('3 GB free', self._attention('box-a')['failed'])

    def test_work_lost_in_the_last_day(self):
        self._unit(host=self.box, state='failed', error_kind='host_lost', ended_at=timezone.now())
        self.assertIn('1 unit(s) lost', self._attention('box-a')['failed'])

    def test_lost_work_older_than_a_day_is_forgotten(self):
        self._unit(
            host=self.box,
            state='failed',
            error_kind='host_lost',
            ended_at=timezone.now() - timedelta(days=2),
        )
        self.assertEqual(self._attention('box-a'), {})

    def _agent(self, version):
        WorkerHost.objects.filter(pk=self.box.pk).update(agent_version=version)
        return self._attention('box-a').get('stale', '')

    def test_an_agent_on_the_servers_release_is_fine(self):
        self.assertEqual(self._attention('box-a'), {})

    def test_an_agent_is_held_to_its_server_not_to_the_newest_box(self):
        server = release.version()
        major, minor, patch = (int(p) for p in server.split('.'))
        # A pre-release of the server's own release is behind it.
        behind, ahead = f'{server}-rc.1', f'{major}.{minor}.{patch + 1}'
        # An upgraded box beside a box from before the one-version rule is not "behind".
        other = mkproject(
            owner=User.objects.create_user('b', 'b@x.com', 'pw'), name='beta', github_repo='o/b'
        )
        attach_box(other, name='box-b', last_seen_at=timezone.now(), agent_version='1.0.0')
        self.assertEqual(self._attention('box-a'), {})
        self.assertEqual(self._agent(behind), f"agent {behind} behind the server's {server}")
        self.assertIn(f"agent {ahead} ahead of the server's {server}", self._agent(ahead))
        self.assertIn('reinstall', self._agent(ahead))

    def test_an_agent_naming_no_release_is_told_to_reinstall(self):
        server = release.version()
        self.assertEqual(self._agent(''), f'agent version unknown — reinstall it to run v{server}')
        self.assertIn('agent version garbage — reinstall', self._agent('garbage'))

    def test_a_pre_release_of_the_next_version_is_ahead_not_ancient(self):
        major, minor, patch = (int(p) for p in release.version().split('.'))
        self.assertIn('ahead of', self._agent(f'{major}.{minor}.{patch + 1}-rc.1'))

    def test_another_minor_is_failed_and_carries_its_verdict(self):
        major, minor, _ = (int(p) for p in release.version().split('.'))
        WorkerHost.objects.filter(pk=self.box.pk).update(agent_version=f'{major}.{minor + 1}.0')
        self.assertIn('ahead of', self._attention('box-a')['failed'])
        [box] = self._boxes()['boxes']
        self.assertEqual(box['version_state'], 'incompatible')

    def test_the_fleet_counts_every_box_off_the_servers_release(self):
        server = release.version()
        major, minor, patch = (int(p) for p in server.split('.'))
        now = timezone.now()
        for name, version, observed in (
            ('behind', f'{server}-rc.1', now),
            ('ahead', f'{major}.{minor}.{patch + 1}', now),
            ('nameless', '', now),
            ('quiet', '0.0.1', None),  # never reported: never_seen covers it
        ):
            mint_host(
                self.project.workspace, name=name, observed_at=observed, agent_version=version
            )
        fleet = self._boxes()
        self.assertEqual((fleet['server_version'], fleet['versions_differ']), (server, 3))
        states = {b['name']: b['version_state'] for b in fleet['boxes']}
        self.assertEqual(
            states,
            {
                'box-a': 'match',
                'behind': 'differs',
                'ahead': 'differs',
                'nameless': 'unknown',
                'quiet': 'unknown',
            },
        )

    def test_work_queued_too_long(self):
        unit = self._unit(state='queued', kind='setup')
        self.assertEqual(self._attention('acme'), {})
        HostWork.objects.filter(pk=unit.pk).update(
            created_at=timezone.now() - timedelta(seconds=WAITING_ALERT_S + 60)
        )
        self.assertIn('queued 11m', self._attention('acme')['waiting'])


class TestHostWorkQueue(BoxesTestCase):
    def _queue(self, **params):
        self.client.force_login(self.staff)
        resp = self.client.get('/ops/host-work', params)
        return resp

    def test_active_units_by_default(self):
        running = self._unit(host=self.box, state='running', kind='tickets')
        self._unit(state='done', kind='setup', ended_at=timezone.now())
        rows = self._queue().json()
        self.assertEqual([r['id'] for r in rows], [running.id])
        self.assertEqual((rows[0]['box'], rows[0]['project_name']), ('box-a', 'acme'))

    def test_filter_by_state(self):
        self._unit(host=self.box, state='running', kind='tickets')
        done = self._unit(state='done', kind='setup', ended_at=timezone.now())
        self.assertEqual([r['id'] for r in self._queue(state='done').json()], [done.id])

    def test_a_queued_unit_says_how_long_it_has_waited(self):
        self._unit(state='queued', kind='setup')
        self.assertIsNotNone(self._queue().json()[0]['waiting_seconds'])

    def test_an_unknown_state_is_400(self):
        self.assertEqual(self._queue(state='bogus').status_code, 400)

    def test_another_workspace_is_visible_to_staff(self):
        other = User.objects.create_user('z', 'z@x.com', 'pw')
        theirs = mkproject(
            owner=other, name='zeta', github_repo='o/z', workspace=workspace_for(other)
        )
        self._unit(project=theirs, workspace_id=theirs.workspace_id, state='queued', kind='setup')
        self.assertIn('zeta', {r['project_name'] for r in self._queue().json()})
