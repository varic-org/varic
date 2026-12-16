"""Settings › About's network facts for a workspace admin (R797 items 8, 9).

Run: infra/scripts/backend_tests.sh devtools.tests.test_server_network_api
"""

from unittest import mock

import requests
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from credentials_core import private_reach

from .. import public_ip
from ..factories import mint_host, workspace_for
from ..models import WorkerHost, WorkspaceMembership

OBSERVED = '/api/devtools/host/observed/'
WORKER_LINE = 'VARIC_PUBLIC_IP=<public IP> in /etc/varic-host/host.env'


def _url(ws):
    return f'/api/devtools/workspaces/{ws.id}/server-network/'


def _listing(raw):
    return mock.patch.object(private_reach, '_installed', private_reach.load(raw, discovered=()))


def _check_in(client, bearer, real_ip, **payload):
    return client.post(
        OBSERVED, {'host_protocol': 2, **payload}, content_type='application/json',
        HTTP_AUTHORIZATION=f'Bearer {bearer}', HTTP_X_REAL_IP=real_ip,
    )  # fmt: skip


@override_settings(VARIC_PUBLIC_IP='93.184.216.34')  # no lookup of the app server's IP
class OnlyThisWorkspacesAdminsSeeIt(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('owner', 'o@example.com', 'pw')
        self.ws = workspace_for(self.owner)

    def _join(self, user, role):
        WorkspaceMembership.objects.create(
            workspace=self.ws, user=user, role=role, status=WorkspaceMembership.Status.ACTIVE
        )

    def test_a_member_and_another_workspaces_owner_get_a_404(self):
        member = User.objects.create_user('m', 'm@example.com', 'pw')
        self._join(member, WorkspaceMembership.Role.MEMBER)
        elsewhere = User.objects.create_user('s', 's@example.com', 'pw')
        workspace_for(elsewhere)
        for who in (member, elsewhere):
            self.client.force_login(who)
            self.assertEqual(self.client.get(_url(self.ws)).status_code, 404, who.username)

    def test_the_owner_and_an_admin_read_it(self):
        admin = User.objects.create_user('a', 'a@example.com', 'pw')
        self._join(admin, WorkspaceMembership.Role.ADMIN)
        for who in (self.owner, admin):
            self.client.force_login(who)
            self.assertEqual(self.client.get(_url(self.ws)).status_code, 200, who.username)


class TheListAndThePublicIps(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('owner', 'o@example.com', 'pw')
        self.ws = workspace_for(self.owner)
        self.client.force_login(self.owner)

    @override_settings(VARIC_PUBLIC_IP='93.184.216.34')
    def test_entries_with_carve_outs_and_workers_seen_three_ways(self):
        seen, a = mint_host(self.ws, name='seen')
        told, b = mint_host(self.ws, name='told')
        mint_host(self.ws, name='silent')
        _check_in(self.client, a, '93.184.216.35')
        _check_in(self.client, b, '172.18.0.1', public_ip='93.184.216.36')
        with _listing('100.64.0.0/10, 10.20.0.0/16'):
            body = self.client.get(_url(self.ws)).json()
        self.assertEqual(
            body['allowlist'],
            {
                'set': True,
                'entries': [
                    {
                        'cidr': '100.64.0.0/10',
                        'except': ['100.100.100.100/32', '100.100.100.200/32'],
                    },
                    {'cidr': '10.20.0.0/16', 'except': []},
                ],
                'config_key': 'VARIC_PRIVATE_ALLOW',
            },
        )
        self.assertEqual(
            body['app_server'],
            {
                'ip': '93.184.216.34',
                'source': 'config',
                'config_line': 'VARIC_PUBLIC_IP=<public IP> in /etc/varic/varic.env',
            },
        )
        rows = {w['name']: w for w in body['workers']}
        self.assertEqual(
            {n: (w['ip'], w['source'], w['config_line']) for n, w in rows.items()},
            {
                'seen': ('93.184.216.35', 'observed', WORKER_LINE),
                'told': ('93.184.216.36', 'config', WORKER_LINE),
                'silent': (None, None, WORKER_LINE),
            },
        )
        self.assertIsNotNone(rows['seen']['seen_at'])
        self.assertIsNone(rows['silent']['seen_at'])

    @override_settings(VARIC_PUBLIC_IP='')
    def test_nothing_set_is_said_as_nothing_set(self):
        public_ip.forget()
        with _listing(''), _answers(*[requests.ConnectionError('no route')] * 2):
            body = self.client.get(_url(self.ws)).json()
        self.assertEqual(body['allowlist']['set'], False)
        self.assertEqual(body['allowlist']['entries'], [])
        self.assertEqual((body['app_server']['ip'], body['app_server']['source']), (None, None))
        self.assertEqual(body['workers'], [])


def _answers(*replies):
    """Each "what's my IP" request gets the next reply: a body, or an exception to raise."""

    def get(url, **_):
        reply = next(it)
        if isinstance(reply, Exception):
            raise reply
        return mock.Mock(ok=True, text=reply + '\n')

    it = iter(replies)
    return mock.patch.object(public_ip.requests, 'get', side_effect=get)


@override_settings(VARIC_PUBLIC_IP='')
class TheAppServersIpIsDetectedWhenNotSet(TestCase):
    def setUp(self):
        public_ip.forget()
        self.addCleanup(public_ip.forget)
        owner = User.objects.create_user('owner', 'o@example.com', 'pw')
        self.ws = workspace_for(owner)
        self.client.force_login(owner)

    def _app(self):
        body = self.client.get(_url(self.ws)).json()['app_server']
        return body['ip'], body['source']

    def test_it_is_asked_once_and_said_as_detected(self):
        with _answers('93.184.216.40') as get:
            self.assertEqual(self._app(), ('93.184.216.40', 'detected'))
            self.assertEqual(self._app(), ('93.184.216.40', 'detected'))
        self.assertEqual(get.call_count, 1)

    def test_the_second_service_answers_when_the_first_fails(self):
        with _answers(requests.Timeout('slow'), '93.184.216.41') as get:
            self.assertEqual(self._app(), ('93.184.216.41', 'detected'))
        self.assertEqual(get.call_args.args[0], public_ip.SERVICES[1])

    def test_a_private_or_garbled_answer_is_never_shown(self):
        with _answers('10.0.0.4', '<html>nope</html>'):
            self.assertEqual(self._app(), (None, None))

    def test_an_ipv6_answer_is_not_taken(self):
        with _answers('2606:4700::1', '2606:4700::2'):
            self.assertEqual(self._app(), (None, None))

    def test_a_failure_is_not_retried_on_every_load(self):
        with _answers(requests.ConnectionError('x'), requests.ConnectionError('y')) as get:
            self.assertEqual(self._app(), (None, None))
            self.assertEqual(self._app(), (None, None))
        self.assertEqual(get.call_count, 2)  # both services once, then the kept failure

    def test_a_failure_is_retried_later(self):
        with _answers(requests.ConnectionError('x'), requests.ConnectionError('y')):
            self._app()
        with (
            mock.patch.object(public_ip.time, 'monotonic', return_value=10**9),
            _answers('93.184.216.42'),
        ):
            self.assertEqual(self._app(), ('93.184.216.42', 'detected'))

    @override_settings(VARIC_PUBLIC_IP='93.184.216.34')
    def test_the_configured_ip_wins_and_nothing_is_asked(self):
        with _answers() as get:
            self.assertEqual(self._app(), ('93.184.216.34', 'config'))
        get.assert_not_called()


class OnlyAPublicAddressIsKept(TestCase):
    def test_nginx_s_public_address_is_kept_and_a_private_one_never(self):
        ws = workspace_for(User.objects.create_user('owner', 'o@example.com', 'pw'))
        host, bearer = mint_host(ws, name='box')
        self.assertEqual(
            _check_in(self.client, bearer, '93.184.216.35', public_ip='10.0.0.4').status_code, 200
        )
        host = WorkerHost.objects.get(pk=host.pk)
        self.assertEqual((host.observed_ip, host.configured_public_ip), ('93.184.216.35', None))
        _check_in(self.client, bearer, '192.168.1.9', public_ip='93.184.216.36')
        host = WorkerHost.objects.get(pk=host.pk)
        self.assertEqual((host.observed_ip, host.configured_public_ip), (None, '93.184.216.36'))
