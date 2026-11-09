"""The desktop holds the hosted workspace's team pass in memory, pushed by the app.

    POST /api/devtools/host/team-pass/   header `X-Varic-Host-Token`   (desktop only)
    GET  /api/devtools/this-computer/    session                       (404 on hosted)

The pass is a bearer token for the hosted model proxy: it is held, never answered back and
never logged. An expired pass reads as absent; offline, the workspace still names the page.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_team_link
"""

from datetime import timedelta
from unittest import skipIf, skipUnless

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, tag
from django.utils import timezone

from .. import team_link

PUSH = '/api/devtools/host/team-pass/'
STATUS = '/api/devtools/this-computer/'
TOKEN = getattr(settings, 'VARIC_HOST_TOKEN', '')
SECRET = 'vmp_' + 's3cr3t' * 8


def a_pass(**over):
    body = {
        'token': SECRET,
        'prefix': SECRET[:12],
        'vendors': ['anthropic', 'openai'],
        'base_urls': {'anthropic': 'https://varic.example/llm/anthropic'},
        'expires_at': (timezone.now() + timedelta(hours=12)).isoformat(),
        'spend_cap_usd': 25.0,
        'workspace': {'id': 7, 'name': 'Acme'},
    }
    return {**body, **over}


class _Link(TestCase):
    def setUp(self):
        team_link.forget()
        self.addCleanup(team_link.forget)
        self.client.force_login(User.objects.create_user('me', 'me@example.com', 'pw'))

    def push(self, body, token=TOKEN):
        return self.client_class().post(
            PUSH, body, content_type='application/json', HTTP_X_VARIC_HOST_TOKEN=token
        )


@tag('desktop')
@skipUnless(TOKEN, 'desktop profile only: hosted has no VARIC_HOST_TOKEN')
class OnTheDesktop(_Link):
    def test_a_pushed_pass_is_held_and_never_answered_or_logged(self):
        with self.assertLogs('varic', level='DEBUG') as logs:
            res = self.push({'workspace': {'id': 7, 'name': 'Acme'}, 'pass': a_pass()})
            status = self.client.get(STATUS)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res['Cache-Control'], 'no-store')
        self.assertEqual(status.status_code, 200)
        for body in (res.content.decode(), status.content.decode(), '\n'.join(logs.output)):
            self.assertNotIn(SECRET, body)
        self.assertEqual(
            status.json(),
            {
                'workspace': {'id': 7, 'name': 'Acme'},
                'team': {
                    'online': True,
                    'vendors': ['anthropic', 'openai'],
                    'reason': '',
                    'expires_at': status.json()['team']['expires_at'],
                },
            },
        )
        link = team_link.current()
        self.assertEqual((link.workspace_id, link.token), (7, SECRET))
        self.assertEqual(link.base_url('anthropic'), 'https://varic.example/llm/anthropic')

    def test_without_the_apps_token_the_push_is_403_and_nothing_is_held(self):
        for token in ('', TOKEN + 'x', 'tökén'):
            with self.subTest(token=token):
                res = self.push({'workspace': {'id': 7, 'name': 'A'}, 'pass': a_pass()}, token)
                self.assertEqual(res.status_code, 403)
        signed_in = self.client.post(
            PUSH, {'workspace': {'id': 7, 'name': 'A'}}, content_type='application/json'
        )
        self.assertEqual(signed_in.status_code, 403)
        self.assertIsNone(team_link.current())

    def test_an_expired_pass_reads_as_absent(self):
        gone = (timezone.now() - timedelta(seconds=1)).isoformat()
        self.push({'workspace': {'id': 7, 'name': 'Acme'}, 'pass': a_pass(expires_at=gone)})
        self.assertIsNone(team_link.current().token)
        team = self.client.get(STATUS).json()['team']
        self.assertEqual((team['online'], team['vendors'], team['reason']), (False, [], 'expired'))

    def test_offline_keeps_the_workspace_and_says_why(self):
        res = self.push({'workspace': {'id': 7, 'name': 'Acme'}, 'pass': None, 'reason': 'offline'})
        self.assertEqual(res.status_code, 200, res.content)
        body = self.client.get(STATUS).json()
        self.assertEqual(body['workspace'], {'id': 7, 'name': 'Acme'})
        self.assertEqual(
            body['team'], {'online': False, 'vendors': [], 'reason': 'offline', 'expires_at': None}
        )

    def test_a_pass_for_another_workspace_than_the_pushed_one_is_refused(self):
        res = self.push({'workspace': {'id': 8, 'name': 'Other'}, 'pass': a_pass()})
        self.assertEqual(res.status_code, 400)
        self.assertIsNone(team_link.current())

    def test_before_any_push_there_is_no_workspace(self):
        self.assertEqual(
            self.client.get(STATUS).json(),
            {
                'workspace': None,
                'team': {
                    'online': False,
                    'vendors': [],
                    'reason': 'signed_out',
                    'expires_at': None,
                },
            },
        )

    def test_the_status_needs_a_session(self):
        self.assertEqual(self.client_class().get(STATUS).status_code, 401)


@skipIf(TOKEN, 'hosted profile only')
class NoSuchRouteOnHosted(_Link):
    def test_both_paths_are_404(self):
        self.assertEqual(self.client.get(STATUS).status_code, 404)
        res = self.push({'workspace': {'id': 7, 'name': 'A'}, 'pass': a_pass()}, 'x' * 64)
        self.assertEqual(res.status_code, 404)
