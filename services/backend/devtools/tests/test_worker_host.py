"""The worker box exists: WorkerHost, its token, and the two endpoints it speaks.

A box is one machine that may serve many repos. It is NOT a RunnerToken (one per
project, by constraint). The properties asserted here are the ones that are expensive to get wrong later:

  * the token IS the box — no X-varic-Host header, and an unauthenticated non-ASCII
    token must 401 rather than 500 (compare_digest raises TypeError on codepoints >127);
  * observed_* columns are HOST-owned and nothing else is;
  * a box serves the projects ASSIGNED to it (`Project.box`) and nothing else, minus an
    explicit exclusion. It superseded D1's allow-everything default the day boxes became
    one workspace's machines (migration 0127).

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_worker_host
"""

import os
from datetime import timedelta

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from devtools.factories import mint_host, mkproject, workspace_for
from devtools.models import Project, WorkerHost, WorkerHostProject

OBSERVED = '/api/devtools/host/observed/'
ASSIGNMENTS = '/api/devtools/host/assignments/'


class TestWorkerHostAuth(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.project = Project.objects.create(owner=self.user, name='p', github_repo='o/r')
        self.host, self.token = mint_host(None, name='varic-hetzner')

    def _get(self, token):
        return self.client.get(ASSIGNMENTS, HTTP_AUTHORIZATION=f'Bearer {token}')

    def test_token_authenticates_and_stamps_last_seen(self):
        self.assertIsNone(self.host.last_seen_at)
        self.assertEqual(self._get(self.token).status_code, 200)
        self.host.refresh_from_db()
        self.assertIsNotNone(self.host.last_seen_at, 'the poll left no liveness trace')

        # Coarsened exactly like RunnerTokenAuth: a 5s poll loop must not write a row
        # per request for a field nobody reads at that resolution.
        fresh = timezone.now() - timedelta(minutes=2)
        WorkerHost.objects.filter(pk=self.host.pk).update(last_seen_at=fresh)
        self._get(self.token)
        self.host.refresh_from_db()
        self.assertEqual(self.host.last_seen_at, fresh, 'coarsening lost — a write per poll')

        stale = timezone.now() - timedelta(minutes=6)
        WorkerHost.objects.filter(pk=self.host.pk).update(last_seen_at=stale)
        self._get(self.token)
        self.host.refresh_from_db()
        self.assertGreater(self.host.last_seen_at, stale)

    def test_a_box_whose_runtime_names_itself_at_length_still_checks_in(self):
        """A distro Docker answers `--version` in 52 characters; the column holds 40. The
        report was a 500 every minute, so the box never recorded a probe or took its work."""
        long = 'Docker version 28.2.2, build 28.2.2-0ubuntu1~22.04.1'
        res = self.client.post(
            OBSERVED,
            data={'runtime_version': long, 'container_runtime': 'docker', 'host_protocol': 2},
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(res.status_code, 200)
        self.host.refresh_from_db()
        self.assertEqual(self.host.runtime_version, long[:40])
        self.assertIsNotNone(self.host.observed_at)

    def test_unknown_token_401s_and_a_non_ascii_token_does_not_500(self):
        self.assertEqual(self._get('0' * 64).status_code, 401)
        # compare_digest raises TypeError on any codepoint >127. Without the .isascii()
        # guard an UNAUTHENTICATED caller turns every host route into a 500.
        self.assertEqual(self._get('tökén').status_code, 401)
        self.assertEqual(self._get('').status_code, 401)

    def test_assignments_lists_only_authorised_projects_and_sets_no_store(self):
        Project.objects.filter(pk=self.project.pk).update(box=self.host)
        other = Project.objects.create(owner=self.user, name='q', github_repo='o/q', box=self.host)
        gone = Project.objects.create(owner=self.user, name='z', github_repo='o/z', box=self.host)
        gone.deleted_at = timezone.now()
        gone.save()
        Project.objects.create(owner=self.user, name='u', github_repo='o/u')
        WorkerHostProject.objects.create(host=self.host, project=other, allowed=False)

        r = self._get(self.token)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Cache-Control'], 'no-store')
        ids = [row['project_id'] for row in r.json()['projects']]
        self.assertEqual(ids, [self.project.id], 'an excluded, deleted or unassigned project')
        # No secret rides this response — the derived per-project RunnerToken is fetched
        # out of band by the ticket work kind, and minting one here for every project in
        # the deployment would be a write on a 60s poll.
        self.assertNotIn('runner_token', r.json()['projects'][0])

    def test_observed_writes_only_host_owned_columns(self):
        self.host.work_kinds = ['setup']
        self.host.max_concurrent = 3
        self.host.save()
        r = self.client.post(
            OBSERVED,
            data={
                'agent_version': '0.1.0',
                'container_runtime': 'docker',
                'runtime_version': '28.4.0',
                'isolation': {'cgroup_limits_enforced': True, 'userns': 'host'},
                'disk_free_gb': 412,
                'workspace_root': '/var/lib/varic/work',
                # Control-plane columns. The box does not own these and must not move
                # them, whatever it sends.
                'name': 'i-renamed-myself',
                'enabled': False,
                'work_kinds': ['tickets', 'setup', 'builds'],
                'max_concurrent': 99,
            },
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(r.status_code, 200)
        self.host.refresh_from_db()
        self.assertEqual(self.host.container_runtime, 'docker')
        self.assertEqual(self.host.runtime_version, '28.4.0')
        self.assertEqual(self.host.disk_free_gb, 412)
        self.assertTrue(self.host.isolation['cgroup_limits_enforced'])
        self.assertIsNotNone(self.host.observed_at)
        self.assertEqual(self.host.name, 'varic-hetzner', 'the box renamed itself')
        self.assertTrue(self.host.enabled, 'the box disabled itself')
        self.assertEqual(self.host.work_kinds, ['setup'], 'the box granted itself work kinds')
        self.assertEqual(self.host.max_concurrent, 3, 'the box raised its own concurrency')
        # The box is told what the control plane decided, so it can log a refusal
        # instead of polling into silence.
        self.assertEqual(r.json()['work_kinds'], ['setup'])
        self.assertEqual(r.json()['max_concurrent'], 3)
        self.assertEqual(r.json()['host_protocol'], 2)


class TestBoxScope(TestCase):
    """A box serves the projects assigned to it -- never "every project in the deployment"."""

    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.box = WorkerHost.objects.create(name='mine', workspace=workspace_for(self.user))
        self.a = mkproject(owner=self.user, name='a', github_repo='o/a', box=self.box)
        self.b = mkproject(owner=self.user, name='b', github_repo='o/b', box=self.box)
        self.c = mkproject(owner=self.user, name='c', github_repo='o/c')

    def _names(self, box):
        return sorted(box.authorised_projects().values_list('name', flat=True))

    def test_a_box_serves_only_the_projects_assigned_to_it(self):
        self.assertEqual(self._names(self.box), ['a', 'b'])
        Project.objects.filter(pk=self.c.pk).update(box=self.box)
        self.assertEqual(self._names(self.box), ['a', 'b', 'c'])

    def test_a_fresh_box_serves_nothing(self):
        self.assertEqual(self._names(WorkerHost.objects.create(name='fresh')), [])

    def test_an_explicit_exclusion_is_honoured(self):
        WorkerHostProject.objects.create(host=self.box, project=self.b, allowed=False)
        self.assertEqual(self._names(self.box), ['a'])


class TestWorkersConsole(TestCase):
    """The deployment-level Workers page (D2) — mint once, then list what checked in."""

    def setUp(self):
        self.staff = User.objects.create(username='ops', is_staff=True)
        self.plain = User.objects.create(username='dev')

    def test_a_minted_token_is_returned_once_and_never_listed(self):
        self.client.force_login(self.staff)
        r = self.client.post(
            '/api/devtools/workers/',
            data={'name': 'varic-hetzner'},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200)
        token = r.json()['token']
        self.assertEqual(len(token), 64)

        listed = self.client.get('/api/devtools/workers/')
        self.assertEqual(listed.status_code, 200)
        row = listed.json()[0]
        self.assertEqual(row['name'], 'varic-hetzner')
        self.assertNotIn('token', row, 'the token is shown once, at mint, and never again')
        self.assertIsNone(row['last_seen_at'], 'a box that never checked in must say so')
        self.assertEqual(row['container_runtime'], '')

    def test_a_box_name_is_unique_within_its_workspace_only(self):
        self.client.force_login(self.staff)
        mine = workspace_for(self.staff).id
        theirs = workspace_for(self.plain).id

        def mint(workspace_id):
            return self.client.post(
                '/api/devtools/workers/',
                data={'name': 'box', 'workspace_id': workspace_id},
                content_type='application/json',
            ).status_code

        self.assertEqual(mint(mine), 200)
        self.assertEqual(mint(theirs), 200)
        self.assertEqual(mint(mine), 409)
        self.assertEqual(WorkerHost.objects.get(workspace_id=theirs).name, 'box')

    def test_the_fleet_is_staff_only(self):
        self.client.force_login(self.plain)
        self.assertEqual(self.client.get('/api/devtools/workers/').status_code, 403)
        self.assertEqual(
            self.client.post(
                '/api/devtools/workers/',
                data={'name': 'mine'},
                content_type='application/json',
            ).status_code,
            403,
        )


class TestBoxWorkspaceBackfill(TestCase):
    """Migration 0127: a box is placed only when its history names ONE workspace."""

    def setUp(self):
        from devtools.models import HostWork

        self.HostWork = HostWork
        self.alice = User.objects.create(username='alice')
        self.bob = User.objects.create(username='bob')
        self.a1 = mkproject(owner=self.alice, name='a1', github_repo='o/a1')
        self.a2 = mkproject(owner=self.alice, name='a2', github_repo='o/a2')
        self.b1 = mkproject(owner=self.bob, name='b1', github_repo='o/b1')

    def _run(self):
        from devtools.models.runs.worker_host import backfill_box_workspaces

        backfill_box_workspaces(WorkerHost, WorkerHostProject, Project, self.HostWork)

    def test_a_single_workspace_box_is_placed_and_its_projects_point_at_it(self):
        box = WorkerHost.objects.create(name='solo')
        for p in (self.a1, self.a2):
            WorkerHostProject.objects.create(host=box, project=p)
        work = self.HostWork.objects.create(project=self.a1)
        self._run()
        box.refresh_from_db()
        self.assertEqual(box.workspace_id, self.a1.workspace_id)
        self.assertEqual(
            sorted(Project.objects.filter(box=box).values_list('name', flat=True)), ['a1', 'a2']
        )
        work.refresh_from_db()
        self.assertEqual(work.workspace_id, self.a1.workspace_id)

    def test_a_box_spanning_two_workspaces_stays_unplaced_and_serves_nothing(self):
        box = WorkerHost.objects.create(name='shared')
        for p in (self.a1, self.b1):
            WorkerHostProject.objects.create(host=box, project=p)
        self._run()
        box.refresh_from_db()
        self.assertIsNone(box.workspace_id)
        self.assertFalse(Project.objects.filter(box=box).exists())
