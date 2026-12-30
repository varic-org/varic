"""A workspace's outside people, as its owners and admins list, link and unlink them; a plain
member is refused. A Teams person is looked up once a day for their email, only when they
mention the agent or message it directly.

Run: SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh devtools.tests.test_outside_people_api
"""

from decimal import Decimal

from django.contrib.auth.models import User
from django.test import tag
from django.utils import timezone

from devtools import outside_people
from devtools.factories import workspace_for
from devtools.models import AgentTurn, AgentUsage, OutsidePerson, WorkspaceMembership
from devtools.tests.test_cloud_agents import AgentCase
from devtools.tests.test_teams_auth import TENANT, TeamsCase, message

Status, Role = WorkspaceMembership.Status, WorkspaceMembership.Role


@tag('desktop')
class OutsidePeopleApiTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.ws = self.project.workspace_id
        self.url = f'/api/devtools/workspaces/{self.ws}/outside-people/'
        self.rahul = outside_people.record(
            self.ws, outside_people.claim('slack', 'U5', 'Rahul', 'rahul@acme.io', vouched=True)
        )
        self.bot = outside_people.record(self.ws, outside_people.claim('webhook', 'b', 'ci-bot'))
        AgentUsage.objects.create(agent_id=self.agent['id'], session=1, source='trigger',
                                  status='done', priced_by='harness', cost_usd=Decimal('0.1'),
                                  ended_at=timezone.now(), person=self.rahul)  # fmt: skip

    def mate(self, name, role=Role.MEMBER, status=Status.ACTIVE):
        u = User.objects.create_user(name, f'{name}@t.com', 'pw', first_name=name.title())
        WorkspaceMembership.objects.create(workspace_id=self.ws, user=u, role=role, status=status)
        return u

    def test_an_admin_lists_them_with_their_runs_and_filters(self):
        got = self.client.get(self.url).json()
        rahul = next(p for p in got if p['id'] == self.rahul.pk)
        self.assertEqual({k: rahul[k] for k in rahul if k != 'last_seen'}, {
            'id': self.rahul.pk, 'name': 'Rahul', 'via': 'slack', 'email': 'rahul@acme.io',
            'vouched': True, 'member': None, 'linked_how': '', 'runs_30d': 1,
        })  # fmt: skip
        self.assertTrue(rahul['last_seen'])
        self.assertEqual([p['name'] for p in self.client.get(f'{self.url}?q=acme').json()],
                         ['Rahul'])  # fmt: skip
        outside_people.link(self.rahul, self.user)
        self.assertEqual([p['name'] for p in self.client.get(f'{self.url}?linked=yes').json()],
                         ['Rahul'])  # fmt: skip
        self.assertEqual([p['name'] for p in self.client.get(f'{self.url}?linked=no').json()],
                         ['ci-bot'])  # fmt: skip

    def test_link_to_a_member_then_unlink_and_it_stays_unlinked(self):
        ana = self.mate('ana')
        r = self.post(f'{self.url}{self.rahul.pk}/link/', {'user_id': ana.pk})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()['member'], r.json()['linked_how']),
                         ({'user_id': ana.pk, 'name': 'Ana', 'email': 'ana@t.com'}, 'admin'))  # fmt: skip
        r = self.post(f'{self.url}{self.rahul.pk}/unlink/')
        self.assertEqual((r.json()['member'], r.json()['linked_how']), (None, 'admin'))

    def test_link_refuses_an_unvouched_person_and_someone_who_is_no_active_member(self):
        ana = self.mate('ana')
        r = self.post(f'{self.url}{self.bot.pk}/link/', {'user_id': ana.pk})
        self.assertEqual(r.status_code, 400)
        for who in (self.mate('inv', status=Status.INVITED),
                    User.objects.create_user('x', 'x@t.com', 'pw')):  # fmt: skip
            r = self.post(f'{self.url}{self.rahul.pk}/link/', {'user_id': who.pk})
            self.assertEqual(r.status_code, 400)
        self.assertIsNone(OutsidePerson.objects.get(pk=self.rahul.pk).user_id)

    def test_a_plain_member_is_refused_and_another_workspace_s_person_is_not_found(self):
        self.client.force_login(self.mate('plain'))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.post(f'{self.url}{self.rahul.pk}/unlink/').status_code, 403)
        self.client.force_login(self.user)
        other = workspace_for(User.objects.create_user('o', 'o@t.com', 'pw'))
        away = outside_people.record(other.pk, outside_people.claim('slack', 'U5', vouched=True))
        self.assertEqual(self.post(f'{self.url}{away.pk}/unlink/').status_code, 404)


@tag('desktop')
class TeamsPersonTests(TeamsCase):
    def setUp(self):
        super().setUp()
        self.answers['/members/'] = {
            'id': '29:U1',
            'name': 'Nishit',
            'email': 'nishit@acme.io',
            'tenantId': TENANT,
        }

    def lookups(self):
        return [u for m, u, _ in self.calls if m == 'GET' and '/members/' in u]

    def test_a_mention_names_the_person_with_their_email_looked_up_once_a_day(self):
        self.trigger()
        self.deliver(message())
        self.deliver(message('again', id='1002'))
        p = OutsidePerson.objects.get()
        self.assertEqual((p.via, p.ref, p.name, p.email, p.vouched),
                         ('teams', 'U1', 'Nishit', 'nishit@acme.io', True))  # fmt: skip
        self.assertEqual(len(self.lookups()), 1)
        self.assertNotIn('messageid', self.lookups()[0])
        self.assertEqual(AgentTurn.objects.first().events.first().payload['invoker']['ref'], 'U1')

    def test_a_channel_message_that_mentions_no_one_looks_up_no_one(self):
        self.trigger('watch')
        self.deliver(message('just talking', mention=False))
        self.assertEqual(self.lookups(), [])
        self.assertFalse(OutsidePerson.objects.exists())

    def test_teams_refusing_the_lookup_still_records_the_person_without_email(self):
        self.status['/members/'] = 403
        self.trigger()
        self.deliver(message())
        self.assertEqual(OutsidePerson.objects.get().email, '')
