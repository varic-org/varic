"""A builder who loses a limited connection loses it for every agent they built: the access dialog
is told whose agents lose it before a save (`dry_run`), and the save unticks it from them. Being
removed from the workspace, or suspended, does the same.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_connection_access_loss
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_connection_access_loss
"""

from django.test import tag

from devtools import agents_sources_loss
from devtools.models import Agent, WorkspaceMembership

from ..models import Connection
from .test_connection_access_routes import EVERYONE, RESTRICTED, People


class Builders(People):
    """A built Triage (every source) and Notes (Payroll, Read and write, and Open); O built Ops.
    Payroll and Errors are limited to A."""

    def setUp(self):
        super().setUp()
        self.a.first_name, self.a.last_name = 'Asha', 'Rao'
        self.a.save()
        self.triage = Agent.objects.create(workspace=self.ws, name='Triage', created_by=self.a)
        ids = [str(self.db.id), str(self.open.id)]
        self.notes = Agent.objects.create(workspace=self.ws, name='Notes', created_by=self.a,
                                          sources={'ids': ids, 'change': [str(self.db.id)]})  # fmt: skip
        self.ops = Agent.objects.create(workspace=self.ws, name='Ops', created_by=self.o)

    def sources(self, agent):
        return Agent.objects.get(pk=agent.pk).sources

    def ticks(self, agent, row) -> bool:
        s = self.sources(agent)
        return s['ids'] is None or str(row.id) in s['ids']

    def a_loses(self):
        return [{'user_id': self.a.id, 'name': 'Asha Rao',
                 'agents': [{'id': self.notes.id, 'name': 'Notes'},
                            {'id': self.triage.id, 'name': 'Triage'}]}]  # fmt: skip


@tag('desktop')
class TheWarning(Builders):
    def test_a_dry_run_names_whose_agents_lose_it_and_changes_nothing(self):
        r = self.body(
            self.o, self.db, {'access': RESTRICTED, 'user_ids': [self.b.id], 'dry_run': True}
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['losing'], self.a_loses())
        self.assertEqual(self.granted(self.db), {'a'})
        self.assertEqual(self.sources(self.triage), {'ids': None, 'change': []})
        self.assertTrue(self.ticks(self.notes, self.db))

    def test_nobody_loses_it_while_the_builders_keep_it(self):
        for body in (
            {'access': RESTRICTED, 'user_ids': [self.a.id, self.b.id]},
            {'access': EVERYONE},
        ):
            r = self.body(self.o, self.db, {**body, 'dry_run': True})
            self.assertEqual(r.json()['losing'], [], body)

    def test_an_agent_not_ticking_it_is_not_named(self):
        Agent.objects.filter(pk=self.triage.pk).update(
            sources={'ids': [str(self.open.id)], 'change': []}
        )
        r = self.body(self.o, self.db, {'access': RESTRICTED, 'user_ids': [], 'dry_run': True})
        self.assertEqual([a['name'] for a in r.json()['losing'][0]['agents']], ['Notes'])

    def test_switching_to_chosen_people_without_the_builder_warns_too(self):
        r = self.body(
            self.o, self.open, {'access': RESTRICTED, 'user_ids': [self.b.id], 'dry_run': True}
        )
        self.assertEqual(r.json()['losing'], self.a_loses())
        self.assertEqual(Connection.objects.get(pk=self.open.pk).access, EVERYONE)

    def test_a_dry_run_is_refused_like_a_save(self):
        r = self.body(self.b, self.db, {'access': EVERYONE, 'dry_run': True})
        self.assertEqual(r.status_code, 403, r.content)


@tag('desktop')
class TheSave(Builders):
    def test_leaving_the_builder_out_unticks_it_from_their_agents_only(self):
        r = self.set(self.o, self.db, RESTRICTED, self.b)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['losing'], self.a_loses())
        triage = self.sources(self.triage)
        self.assertNotIn(str(self.db.id), triage['ids'])
        self.assertIn(str(self.open.id), triage['ids'])
        self.assertIn(str(self.src.id), triage['ids'])
        self.assertEqual(self.sources(self.notes), {'ids': [str(self.open.id)], 'change': []})
        self.assertEqual(self.sources(self.ops), {'ids': None, 'change': []})

    def test_switching_an_open_one_to_chosen_people_without_them_unticks_it(self):
        self.set(self.o, self.open, RESTRICTED, self.b)
        self.assertFalse(self.ticks(self.notes, self.open))
        self.assertFalse(self.ticks(self.triage, self.open))
        self.assertTrue(self.ticks(self.notes, self.db))

    def test_keeping_the_builder_unticks_nothing(self):
        self.set(self.o, self.db, RESTRICTED, self.a, self.b)
        self.assertEqual(self.sources(self.triage), {'ids': None, 'change': []})
        self.assertTrue(self.ticks(self.notes, self.db))


@tag('desktop')
class LeavingTheWorkspace(Builders):
    def test_a_removed_builders_agents_lose_what_was_limited_and_keep_what_is_open(self):
        self.client.force_login(self.o)
        r = self.client.delete(f'/api/devtools/workspaces/{self.ws.id}/members/{self.a.id}/')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.sources(self.notes), {'ids': [str(self.open.id)], 'change': []})
        triage = self.sources(self.triage)['ids']
        self.assertNotIn(str(self.db.id), triage)
        self.assertNotIn(str(self.src.id), triage)
        self.assertIn(str(self.open.id), triage)
        self.assertEqual(self.sources(self.ops), {'ids': None, 'change': []})

    def test_a_suspended_builders_agents_lose_it_too(self):
        self.client.force_login(self.o)
        r = self.client.post(f'/api/devtools/workspaces/{self.ws.id}/members/{self.a.id}/suspend/')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(self.ticks(self.notes, self.db))
        self.assertFalse(self.ticks(self.triage, self.src))
        self.assertTrue(self.ticks(self.triage, self.open))
        self.assertEqual(
            WorkspaceMembership.objects.get(workspace=self.ws, user=self.a).status,
            WorkspaceMembership.Status.SUSPENDED,
        )


@tag('desktop')
class UntickReadsAgain(Builders):
    def test_an_untick_works_on_the_sources_as_saved_not_as_it_was_handed(self):
        stale = Agent.objects.get(pk=self.notes.pk)
        Agent.objects.filter(pk=self.notes.pk).update(
            sources={'ids': [str(self.db.id), str(self.src.id)], 'change': []}
        )
        agents_sources_loss.untick(stale, {self.db.id})
        self.assertEqual(self.sources(self.notes), {'ids': [str(self.src.id)], 'change': []})
