"""The team's cloud projects in the desktop's AI Chat (`team_projects`, `boxlink/project_read`).

THE TEST THAT MATTERS is `OneLocalOneCloud`: a turn on this computer with a LOCAL project and
the team's CLOUD project both ticked answers from both -- the local one read on this
computer's box, the cloud one read on ITS box through the Varic server's real route, on the
team pass -- and the line under the answer names both, each at its commit.

The Varic server is this process's own `boxlink` app (a Starlette TestClient), so the pass, the
membership check, `chat_projects.readable` and the route are the real ones. The boxes are fake
readers; no model and no network is called.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_team_projects
"""

import json
from datetime import timedelta
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client, TransactionTestCase, tag
from django.utils import timezone
from starlette.testclient import TestClient

from boxlink import app as boxlink
from boxlink import llm_limits
from devtools import llm_tokens, team_link, team_projects
from devtools.factories import attach_box, mkproject
from devtools.models import ProjectCredential, Workspace, WorkspaceMembership
from llm_core.providers.vendor_tools import RoundResult

from .test_chat_projects import FakeReader
from .test_chat_vendor_rounds import _final_result
from .test_llm_proxy import FakeRedis
from .test_llm_proxy_member import MemberPassTestCase

ROOT = 'https://varic.test'


class _Boxes:
    """Every project's checkout is a `FakeReader`, online."""

    def fake_boxes(self):
        readers = {}

        def reader_for(project):
            return readers.setdefault(project.id, FakeReader(project))

        for target, side in (
            ('devtools.box_code.reader_for', reader_for),
            ('devtools.box_code.online', lambda box: box is not None),
        ):
            patcher = patch(target, side_effect=side)
            patcher.start()
            self.addCleanup(patcher.stop)


# ── the hosted half: the routes ──────────────────────────────────────────────


class TheRoutes(_Boxes, MemberPassTestCase):
    def setUp(self):
        super().setUp()
        self.fake_boxes()
        self.backend = mkproject(name='backend', owner=self.user, github_repo='acme/backend')
        attach_box(self.backend)
        mkproject(name='no-box', owner=self.user)  # no checkout: nothing to read
        stranger = User.objects.create(username='stranger')
        self.theirs = mkproject(name='theirs', owner=stranger)
        attach_box(self.theirs)

    def get(self, token=None):
        return self.http.get(
            '/llm/projects', headers={'authorization': f'Bearer {token or self.token}'}
        )

    def read(self, body, token=None):
        return self.http.post(
            '/llm/project/read',
            headers={'authorization': f'Bearer {token or self.token}'},
            content=json.dumps(body),
        )

    def test_lists_the_workspaces_projects_that_have_a_box(self):
        got = self.get()
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual(
            got.json(),
            {
                'projects': [
                    {
                        'id': self.backend.id,
                        'name': 'backend',
                        'repo': 'acme/backend',
                        'online': True,
                    }
                ]
            },
        )

    def test_a_read_reaches_that_projects_own_box(self):
        got = self.read(
            {'project': self.backend.id, 'tool': 'read_file', 'args': {'path': 'settings.py'}}
        )
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual(
            got.json(), {'text': 'backend:settings.py: MMI_ENABLED = True', 'is_error': False}
        )
        head = self.read({'project': self.backend.id, 'tool': 'head', 'args': {}})
        self.assertEqual(head.json()['text'], 'a1b2c3d4e5')

    def test_a_project_outside_the_pass_is_not_read(self):
        got = self.read({'project': self.theirs.id, 'tool': 'read_file', 'args': {'path': 'x'}})
        self.assertEqual(got.status_code, 404)
        self.assertIn(str(self.theirs.id), got.json()['error']['message'])

    def test_only_the_named_reads_and_a_live_pass(self):
        bad = self.read({'project': self.backend.id, 'tool': 'run', 'args': {'argv': ['id']}})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.get(token='vmp_' + 'x' * 40).status_code, 401)


# ── the desktop half: one local project and one cloud project, one turn ──────


@tag('desktop')
@skipUnless(getattr(settings, 'VARIC_HOST_TOKEN', ''), 'desktop profile only')
class OneLocalOneCloud(_Boxes, TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user('two-u', 't@t.com', 'pw')
        # The team's workspace on its Varic server, the person a member, its cloud project.
        self.team = Workspace.objects.create(name='Acme', slug='acme', created_by=self.user)
        WorkspaceMembership.objects.create(
            workspace=self.team,
            user=self.user,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        self.cloud = mkproject(
            name='backend',
            owner=self.user,
            workspace=self.team,
            github_repo='acme/backend',
            cloud_workspace_id=self.team.id,
        )
        # In one process the server's rows are under this computer's scope too
        # (`this_computer.scope_q`); on a real server that scope is empty.
        attach_box(self.cloud)
        # This computer: the open project and a LOCAL one beside it, both of the team's tag.
        self.project = mkproject(
            name='P', owner=self.user, github_repo='o/r', cloud_workspace_id=self.team.id
        )
        self.project.provider_pin = 'openai'
        self.project.save(update_fields=['provider_pin'])
        cred = ProjectCredential(project=self.project)
        cred.extra_provider_keys = {'openai': 'sk-oai-test'}
        cred.save()
        self.local = mkproject(
            name='scratch', owner=self.user, execution_mode='local', cloud_workspace_id=self.team.id
        )
        attach_box(self.local)
        self.fake_boxes()

        # The Varic server is boxlink in this process; the desktop holds a real member pass.
        llm_limits._client = FakeRedis()
        self.addCleanup(setattr, llm_limits, '_client', None)
        self.http = TestClient(boxlink.app)
        self.http.__enter__()
        self.addCleanup(self.http.__exit__, None, None, None)
        token = llm_tokens.mint_member(self.user, self.team, [])
        team_link.push(
            {'id': self.team.id, 'name': 'Acme'},
            {
                'token': token,
                'vendors': [],
                'expires_at': timezone.now() + timedelta(hours=12),
                'projects': {
                    'list_url': f'{ROOT}/llm/projects',
                    'read_url': f'{ROOT}/llm/project/read',
                },
            },
            '',
        )
        self.addCleanup(team_link.forget)
        self.server_calls = []
        team_projects.SESSION = _Through(self.http, self.server_calls)
        self.addCleanup(setattr, team_projects, 'SESSION', None)
        self.client = Client()
        self.client.force_login(self.user)

    def _post(self, body):
        resp = self.client.post(
            f'/api/devtools/chat/stream/?project_id={self.project.id}',
            data=json.dumps(body),
            content_type='application/json',
        )
        if resp.status_code == 200:
            resp.consumed_body = b''.join(resp.streaming_content)
        return resp

    def test_the_picker_lists_both_with_their_pills(self):
        got = self.client.get(f'/api/devtools/chat/projects/?project_id={self.project.id}').json()
        rows = {r['name']: (r['id'], r['mode'], r['online']) for r in got['projects']}
        self.assertEqual(
            rows,
            {
                'scratch': (f'project-{self.local.id}', 'local', True),
                'backend': (f'project-team-{self.cloud.id}', 'cloud', True),
            },
        )
        self.assertEqual(got['unreached'], '')

    def test_one_turn_answers_from_the_local_and_the_cloud_project(self):
        rounds = [
            _reads(('scratch', 'notes.md'), ('backend', 'settings.py')),
            _final_result('MMI_ENABLED, set in backend; scratch notes say so too.'),
        ]
        with patch('llm_core.providers.vendor_tools.tool_round', side_effect=rounds) as round_:
            resp = self._post({'message': 'which flag enables MMI?'})  # no `sources`: defaults
        self.assertEqual(resp.status_code, 200)
        first = round_.call_args_list[0]
        tools = {t['name']: t for t in first.args[4]}
        self.assertEqual(
            set(tools['read_file']['input_schema']['properties']['project']['enum']),
            {'scratch', 'backend'},
        )
        results = str(round_.call_args_list[1].args[3][-1]['content'])
        # The local one read on this computer's box, the cloud one on ITS box, via the server.
        self.assertIn('scratch:notes.md: MMI_ENABLED = True', results)
        self.assertIn('backend:settings.py: MMI_ENABLED = True', results)
        reads = [c for c in self.server_calls if c['url'].endswith('/llm/project/read')]
        self.assertIn(
            {'project': self.cloud.id, 'tool': 'read_file', 'args': {'path': 'settings.py'}},
            [c['json'] for c in reads],
        )
        done = [
            json.loads(x[6:])
            for x in resp.consumed_body.decode().splitlines()
            if x.startswith('data: ')
        ][-1]
        self.assertEqual(
            sorted(done['sources']['used']), ['backend @ a1b2c3d', 'scratch @ a1b2c3d']
        )

    def test_a_server_that_does_not_answer_lists_its_name_and_the_local_one(self):
        team_projects.SESSION = _Down()
        got = self.client.get(f'/api/devtools/chat/projects/?project_id={self.project.id}').json()
        self.assertEqual([r['name'] for r in got['projects']], ['scratch'])
        self.assertEqual(got['unreached'], 'Acme')


def _reads(*pairs):
    calls = [
        {'id': f't{i}', 'name': 'read_file', 'input': {'path': path, 'project': project}}
        for i, (project, path) in enumerate(pairs)
    ]
    return RoundResult('', calls, 'tool_use', 'm', 1, 1)


class _Through:
    """The desktop's `requests` session, delivered to the in-process Varic server."""

    def __init__(self, http, calls):
        self.http, self.calls = http, calls

    def _path(self, url):
        return url.removeprefix(ROOT)

    def get(self, url, headers=None, timeout=None, allow_redirects=True):
        self.calls.append({'url': url})
        return self.http.get(self._path(url), headers=headers)

    def post(self, url, json=None, headers=None, timeout=None, allow_redirects=True):
        self.calls.append({'url': url, 'json': json})
        return self.http.post(self._path(url), headers=headers, json=json)


class _Down:
    def get(self, *a, **k):
        import requests

        raise requests.ConnectionError('down')

    post = get
