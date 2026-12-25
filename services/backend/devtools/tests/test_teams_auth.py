"""The Teams messaging endpoint takes only what Microsoft signed for a bot and tenant this server
holds: a bad issuer, audience, service URL, tenant, key or expiry is refused and starts nothing.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_teams_auth
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

import time  # noqa: E402
from unittest import mock  # noqa: E402

import jwt  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402

from devtools import agents_inbox, teams_auth  # noqa: E402
from devtools.models import AgentEvent  # noqa: E402
from devtools.tests.test_cloud_agents import AgentCase  # noqa: E402

TENANT = '11111111-1111-1111-1111-111111111111'
APP = '22222222-2222-2222-2222-222222222222'
SVC = 'https://smba.trafficmanager.net/emea/'
BOT = f'28:{APP}'
TEAM = '19:team@thread.tacv2'
CHANNEL = '19:chan@thread.tacv2'
GROUP = '44444444-4444-4444-4444-444444444444'
KID = 'k1'
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
JWK = {**jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True), 'kid': KID,
       'endorsements': ['msteams']}  # fmt: skip


def signed(**claims):
    now, kid = int(time.time()), claims.pop('kid', KID)
    body = {'iss': teams_auth.ISSUER, 'aud': APP, 'serviceurl': SVC, 'nbf': now - 10,
            'exp': now + 300, **claims}  # fmt: skip
    return jwt.encode(body, KEY, algorithm='RS256', headers={'kid': kid})


def message(text='<at>Varic</at> look at the logs', id='1001', conv=CHANNEL, kind='channel',
            mention=True, user='U1', name='Nishit', tenant=TENANT, **extra):  # fmt: skip
    data = {'tenant': {'id': tenant}}
    if kind == 'channel':
        data.update(team={'id': TEAM}, channel={'id': CHANNEL})
    tags = [
        {'type': 'mention', 'text': '<at>Varic</at>', 'mentioned': {'id': BOT, 'name': 'Varic'}}
    ]
    return {'type': 'message', 'id': id, 'serviceUrl': SVC, 'channelId': 'msteams',
            'from': {'id': f'29:{user}', 'aadObjectId': user, 'name': name},
            'recipient': {'id': BOT, 'name': 'Varic'},
            'conversation': {'id': conv, 'conversationType': kind, 'tenantId': tenant},
            'channelData': data, 'text': text, 'entities': tags if mention else [], **extra}  # fmt: skip


class TeamsCase(AgentCase):
    """A workspace with a connected Teams bot; Microsoft's token and Bot Connector stubbed."""

    def setUp(self):
        super().setUp()
        from django.core.cache import cache

        from agentbuilder.models import Connection

        cache.clear()
        self.conn = Connection.objects.create(
            owner=self.user, workspace=self.project.workspace, integration='teams', name='Teams',
            public_config={'tenant_id': TENANT, 'app_id': APP, 'service_url': SVC.rstrip('/'),
                           'bot_name': 'Varic'},
        )  # fmt: skip
        self.conn.secret_config = {'client_secret': 'v4lue~secret'}
        self.conn.save()
        self.calls, self.status = [], {}
        for target, value in (('devtools.teams_auth._fetch', lambda: {KID: JWK}),
                              ('devtools.teams_client.token', lambda *a: 'tok')):  # fmt: skip
            p = mock.patch(target, side_effect=value)
            p.start()
            self.addCleanup(p.stop)

        self.answers = {}  # url part -> the JSON a GET there answers (Graph and Bot Connector)

        def bot_connector(method, url, json=None, headers=None, timeout=None, params=None):
            self.calls.append((method, url, json))
            code = next((c for part, c in self.status.items() if part in url), 201)
            body = next((b for part, b in self.answers.items() if part in url),
                        {'aadGroupId': GROUP, 'value': []})  # fmt: skip
            return mock.Mock(status_code=code, headers={'Retry-After': '0'}, json=lambda: body)

        p = mock.patch('devtools.teams_client.requests.request', side_effect=bot_connector)
        p.start()
        self.addCleanup(p.stop)

    def trigger(self, kind='mention', **config):
        body = {'agent_id': self.agent['id'], 'kind': kind,
                'config': {'channel_id': CHANNEL, **config}}  # fmt: skip
        r = self.post('/api/agents/triggers/', body)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def deliver(self, activity, token=None):
        auth = f'Bearer {signed() if token is None else token}'
        r = self.post('/api/agents/teams/messages/', activity, HTTP_AUTHORIZATION=auth)
        agents_inbox.drain()
        return r

    def posts(self):
        """What the bot posted: (conversation path, activity)."""
        return [(u.split('/v3/conversations/', 1)[1], j) for m, u, j in self.calls
                if m == 'POST' and j and j.get('type') == 'message']  # fmt: skip


class TeamsAuthTests(TeamsCase):
    def setUp(self):
        super().setUp()
        self.trigger()

    def refused(self, status, activity=None, token=None):
        r = self.deliver(activity or message(), token)
        self.assertEqual(r.status_code, status, r.content)
        self.assertFalse(AgentEvent.objects.exists())

    def test_a_request_microsoft_signed_for_this_bot_and_tenant_starts_the_agent(self):
        r = self.deliver(message())
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(AgentEvent.objects.get().source, 'teams')

    def test_no_token_is_refused(self):
        r = self.post('/api/agents/teams/messages/', message())
        self.assertEqual(r.status_code, 401)
        self.assertFalse(AgentEvent.objects.exists())

    def test_another_issuer_is_refused(self):
        self.refused(401, token=signed(iss='https://sts.windows.net/x/'))

    def test_an_expired_token_is_refused(self):
        self.refused(401, token=signed(exp=int(time.time()) - 3600))

    def test_a_key_bot_framework_does_not_publish_is_refused(self):
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = int(time.time())
        forged = jwt.encode({'iss': teams_auth.ISSUER, 'aud': APP, 'serviceurl': SVC,
                             'exp': now + 300}, other, algorithm='RS256', headers={'kid': KID})  # fmt: skip
        self.refused(401, token=forged)
        self.refused(401, token=signed(kid='unknown'))

    def test_another_service_url_than_the_activity_names_is_refused(self):
        self.refused(401, token=signed(serviceurl='https://evil.example/'))

    def test_a_token_for_another_bot_finds_nothing(self):
        self.refused(404, token=signed(aud='33333333-3333-3333-3333-333333333333'))

    def test_another_tenant_than_the_one_bound_finds_nothing(self):
        self.refused(404, activity=message(tenant='99999999-9999-9999-9999-999999999999'))

    def test_a_key_not_endorsed_for_teams_is_refused(self):
        with mock.patch.dict(JWK, endorsements=['skype']):
            self.refused(401)
        bare = {k: v for k, v in JWK.items() if k != 'endorsements'}
        with mock.patch('devtools.teams_auth._fetch', return_value={KID: bare}):
            from django.core.cache import cache

            cache.clear()
            self.refused(401)

    def test_replies_go_only_to_microsofts_service_hosts(self):
        from devtools import teams_client

        for url in (SVC, 'https://smba.trafficmanager.net/amer', 'https://x.botframework.com/'):
            self.assertTrue(teams_client.microsoft(url), url)
        for url in (
            'http://smba.trafficmanager.net/emea',
            'https://169.254.169.254/latest',
            'https://botframework.com.evil.example/',
            'https://evilbotframework.com/',
        ):
            self.assertFalse(teams_client.microsoft(url), url)
