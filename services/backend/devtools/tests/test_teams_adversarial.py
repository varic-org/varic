"""Hostile inputs to the Teams path: a member editing the row through the generic Integrations
save, a flood of tokens naming unknown keys, a malformed key id, long conversation ids.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_teams_adversarial
"""

from unittest import mock

from devtools import teams_auth
from devtools.factories import workspace_for
from devtools.models import AgentEvent
from devtools.tests.test_teams_auth import (  # noqa: I001
    APP,
    JWK,
    KID,
    SVC,
    TENANT,
    TeamsCase,
    message,
    signed,
)

OTHER_APP = '66666666-6666-6666-6666-666666666666'
OTHER_TENANT = '77777777-7777-7777-7777-777777777777'


class GenericSaveTests(TeamsCase):
    """The generic PUT /connections/{id}/ with the secret left blank (unchanged)."""

    def setUp(self):
        super().setUp()
        cloud = mock.patch('devtools.local_box.on_this_computer', return_value=False)
        cloud.start()
        self.addCleanup(cloud.stop)

    def edit(self, conn, **public):
        body = {'integration': 'teams', 'name': 'Teams', 'public_config': public, 'secrets': {}}
        return self.client.put(f'/api/agent/workflow/connections/{conn.pk}/', data=body,
                               content_type='application/json')  # fmt: skip

    def test_an_edit_cannot_take_another_workspaces_bot(self):
        from django.contrib.auth.models import User

        from agentbuilder.models import Connection

        other = workspace_for(User.objects.create_user('teams-victim', 'v@t.com', 'pw'))
        victim = Connection.objects.create(
            owner=self.user, workspace=other, integration='teams', name='Teams',
            public_config={'tenant_id': OTHER_TENANT, 'app_id': OTHER_APP,
                           'service_url': SVC.rstrip('/')},
        )  # fmt: skip
        victim.secret_config = {'client_secret': 's'}
        victim.save()
        r = self.edit(self.conn, tenant_id=TENANT, app_id=OTHER_APP)
        heard = self.deliver(message(tenant=OTHER_TENANT), token=signed(aud=OTHER_APP))
        self.assertEqual(heard.status_code, 200, f'victim Teams now {heard.status_code}')
        self.assertGreaterEqual(r.status_code, 400, f'saved: {r.content}')

    def test_an_edit_cannot_move_the_tenant_without_microsoft(self):
        r = self.edit(self.conn, tenant_id=OTHER_TENANT, app_id=APP)
        self.assertGreaterEqual(r.status_code, 400, f'saved: {r.content}')

    def test_an_edit_cannot_point_replies_at_another_host(self):
        r = self.edit(self.conn, tenant_id=TENANT, app_id=APP,
                      service_url='http://169.254.169.254/latest')  # fmt: skip
        self.conn.refresh_from_db()
        self.assertNotIn('169.254', self.conn.public_config.get('service_url', ''), r.content)


class KeyFetchTests(TeamsCase):
    def test_unknown_key_ids_do_not_refetch_microsofts_keys_every_request(self):
        fetches = []
        with mock.patch('devtools.teams_auth._fetch',
                        side_effect=lambda: fetches.append(1) or {KID: JWK}):  # fmt: skip
            from django.core.cache import cache

            cache.clear()
            for n in range(20):
                self.deliver(message(id=str(n)), token=signed(kid=f'nope-{n}'))
        self.assertLessEqual(len(fetches), 3, f'{len(fetches)} JWKS fetches for 20 requests')

    def test_a_key_id_that_is_not_a_string_is_a_401(self):
        import base64
        import json

        def part(d):
            return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b'=').decode()

        bad = f'{part({"alg": "RS256", "kid": ["x"]})}.{part({"aud": APP})}.c2ln'
        r = self.deliver(message(), token=bad)
        self.assertEqual(r.status_code, 401, r.content)


class DedupTests(TeamsCase):
    def test_two_messages_in_a_long_dm_conversation_are_two_events(self):
        conv = 'a:1' + 'Q' * 170  # Teams personal conversation ids run past 150 chars
        for aid in ('1700000000001', '1700000000002'):
            r = self.deliver(message(id=aid, conv=conv, kind='personal', mention=False,
                                     text='hi'))  # fmt: skip
            self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(AgentEvent.objects.filter(source='teams').count(), 2)


_ = teams_auth
