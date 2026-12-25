"""Giving a limited connection to agents through the access routes: who sees and sets the agent
list, what a save keeps, and the Integrations row saying it.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_connection_access_agents_routes
"""

from django.test import tag
from django.utils import timezone

from devtools.factories import mkproject, workspace_for
from devtools.models import Agent

from ..models import Connection, ConnectionGrant
from .test_connection_access_routes import BASE, EVERYONE, RESTRICTED, People


class Agents(People):
    def setUp(self):
        super().setUp()
        self.triage = Agent.objects.create(workspace=self.ws, name='Triage')
        self.notes = Agent.objects.create(workspace=self.ws, name='Notes')
        ConnectionGrant.objects.create(connection=self.db, agent=self.triage)

    def agents(self, row):
        return set(row.grants.filter(agent__isnull=False).values_list('agent__name', flat=True))

    def members(self, row):
        return set(row.grants.filter(membership__isnull=False)
                   .values_list('membership__user__username', flat=True))  # fmt: skip


@tag('desktop')
class SettingAgents(Agents):
    def test_agent_ids_replace_the_agent_list_and_left_out_keep_it(self):
        r = self.body(self.o, self.db, {'access': RESTRICTED, 'agent_ids': [self.notes.id]})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.agents(self.db), {'Notes'})
        self.assertEqual(self.members(self.db), {'a'})
        r = self.body(self.o, self.db, {'access': RESTRICTED})
        self.assertEqual(self.agents(self.db), {'Notes'})

    def test_naming_only_people_keeps_the_agents(self):
        r = self.set(self.o, self.db, RESTRICTED, self.b)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((self.members(self.db), self.agents(self.db)), ({'b'}, {'Triage'}))

    def test_opening_to_everyone_drops_the_agents(self):
        self.set(self.o, self.db, EVERYONE)
        self.assertFalse(self.db.grants.exists())

    def test_an_agent_of_another_workspace_or_a_deleted_project_is_a_400(self):
        far = Agent.objects.create(workspace=workspace_for(self.x), name='Far')
        project = mkproject(name='Gone', owner=self.o, workspace=self.ws)
        gone = Agent.objects.create(workspace=self.ws, project=project, name='Gone')
        project.deleted_at = timezone.now()
        project.save(update_fields=['deleted_at'])
        for ids, said in (([far.id], '1 of the agents sent is'), ([far.id, gone.id], '2 of the agents sent are')):  # fmt: skip
            r = self.body(self.o, self.db, {'access': RESTRICTED, 'agent_ids': ids})
            self.assertEqual(r.status_code, 400, r.content)
            self.assertEqual(r.json()['detail'], f'{said} not in this workspace.')
        self.assertEqual(self.agents(self.db), {'Triage'})

    def test_an_agent_already_given_it_stays_after_its_project_is_deleted(self):
        project = mkproject(name='Old', owner=self.o, workspace=self.ws)
        Agent.objects.filter(pk=self.triage.pk).update(project=project)
        project.deleted_at = timezone.now()
        project.save(update_fields=['deleted_at'])
        r = self.body(self.o, self.db, {'access': RESTRICTED, 'agent_ids': [self.triage.id]})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['agents'][0]['project_deleted'], True)

    def test_someone_who_does_not_decide_is_refused(self):
        r = self.body(self.a, self.db, {'access': RESTRICTED, 'agent_ids': []})
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(self.agents(self.db), {'Triage'})


@tag('desktop')
class ReadingAgents(Agents):
    def test_the_agents_are_listed_only_to_someone_who_decides(self):
        for user, want in (
            (self.o, ['Triage']),
            (self.admin, ['Triage']),
            (self.a, []),
            (self.b, []),
        ):
            got = self.read(user, self.db).json()
            self.assertEqual([g['name'] for g in got['agents']], want, user.username)

    def test_the_integrations_row_says_agents_hold_it_to_whoever_may_use_it(self):
        for user, want in ((self.a, True), (self.o, True), (self.b, False)):
            self.client.force_login(user)
            rows = {
                r['name']: r for r in self.client.get(f'{BASE}?workspace_id={self.ws.id}').json()
            }
            self.assertEqual(rows['Payroll']['has_agents'], want, user.username)
            self.assertFalse(rows['Errors']['has_agents'], user.username)
        Connection.objects.filter(pk=self.db.pk).update(access=EVERYONE)
        self.client.force_login(self.o)
        rows = {r['name']: r for r in self.client.get(f'{BASE}?workspace_id={self.ws.id}').json()}
        self.assertFalse(rows['Payroll']['has_agents'])
