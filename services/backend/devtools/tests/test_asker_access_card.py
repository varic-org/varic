"""An agent's Sources card, judged by the person viewing it: a source they can't use is shown,
off, with no detail beyond its name and logo, and they can't tick it; ticks they can't see stay
through their save.

    infra/scripts/backend_tests.sh devtools.tests.test_asker_access_card
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_asker_access_card
"""

from ..models import Agent
from .test_asker_access import AskerCase, _dns

setUpModule, tearDownModule = _dns.start, _dns.stop


class TheCard(AskerCase):
    def card(self, user, agent=True):
        self.client.force_login(user)
        tail = f'&agent_id={self.row.pk}' if agent else ''
        rows = self.client.get(f'/api/agents/sources/?project_id={self.project.id}{tail}').json()
        return {r['name']: r for r in rows}

    def test_a_source_the_viewer_cant_use_is_shown_with_no_detail(self):
        for agent in (True, False):
            rows = self.card(self.other, agent)
            self.assertEqual(set(rows), {'Sentry', 'Linear'})
            sentry = rows['Sentry']
            self.assertTrue(sentry['no_access'])
            self.assertTrue(sentry['limited'])
            self.assertEqual((sentry['host'], sentry['problem']), ('', ''))
            self.assertFalse(rows['Linear']['no_access'])
            self.assertEqual(rows['Linear']['host'], 'mcp.linear.dev')

    def test_someone_who_may_use_it_sees_it_whole(self):
        sentry = self.card(self.granted)['Sentry']
        self.assertFalse(sentry['no_access'])
        self.assertEqual(sentry['host'], 'mcp.sentry.dev')

    def test_no_old_agent_grant_fields_are_sent(self):
        for key in ('agent_given', 'through_agent'):
            self.assertNotIn(key, self.card(self.other)['Sentry'])

    def saves(self, user, ids, change=()):
        self.client.force_login(user)
        return self.patch({'ids': [str(i) for i in ids], 'change': [str(i) for i in change]})

    def test_the_viewer_cant_tick_a_source_they_cant_use(self):
        self.saves(self.user, [])
        r = self.saves(self.other, [self.sentry.id])
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn(str(self.sentry.id), r.json()['detail'])

    def test_a_tick_they_cant_see_stays_through_their_save(self):
        self.saves(self.granted, [self.sentry.id], [self.sentry.id])
        r = self.saves(self.other, [self.linear.id])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Agent.objects.get(pk=self.row.pk).sources,
                         {'ids': sorted([str(self.sentry.id), str(self.linear.id)]),
                          'change': [str(self.sentry.id)]})  # fmt: skip
        self.assertEqual(r.json()['sources'], Agent.objects.get(pk=self.row.pk).sources)


class SavingEverySource(AskerCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.granted)
        self.patch({'ids': [str(self.linear.id)], 'change': []})

    def stored(self):
        return Agent.objects.get(pk=self.row.pk).sources

    def test_every_source_from_someone_who_cant_use_them_all_is_the_list_of_theirs(self):
        self.client.force_login(self.other)
        r = self.patch({'ids': None, 'change': []})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.stored(), {'ids': [str(self.linear.id)], 'change': []})

    def test_their_list_keeps_a_limited_tick_they_cant_see(self):
        self.patch({'ids': [str(self.linear.id), str(self.sentry.id)], 'change': []})
        self.client.force_login(self.other)
        self.patch({'ids': None, 'change': []})
        self.assertEqual(
            sorted(self.stored()['ids']), sorted([str(self.linear.id), str(self.sentry.id)])
        )

    def test_someone_who_may_use_every_source_still_saves_every_source(self):
        self.client.force_login(self.user)
        self.patch({'ids': None, 'change': []})
        self.assertEqual(self.stored(), {'ids': None, 'change': []})


class ANewAgent(AskerCase):
    def test_its_maker_gets_only_the_ticks_they_made(self):
        self.client.force_login(self.other)
        r = self.post('/api/agents/', {'name': 'Fresh', 'project_id': self.project.id,
                                       'sources': {'ids': [str(self.linear.id)], 'change': []}})  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        made = Agent.objects.get(pk=r.json()['id'])
        self.assertEqual(made.sources, {'ids': [str(self.linear.id)], 'change': []})

    def test_every_source_from_a_maker_who_cant_use_them_all_is_their_list(self):
        self.client.force_login(self.other)
        r = self.post('/api/agents/', {'name': 'Fresh', 'project_id': self.project.id,
                                       'sources': {'ids': None, 'change': []}})  # fmt: skip
        self.assertEqual(Agent.objects.get(pk=r.json()['id']).sources,
                         {'ids': [str(self.linear.id)], 'change': []})  # fmt: skip
