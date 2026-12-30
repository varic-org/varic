"""A person pressing Test or Run on a trigger is a person asking: the run uses THEIR access, never
the builder's. Only a run nobody started (a schedule coming due, a webhook delivery) uses the
builder's.

    infra/scripts/backend_tests.sh devtools.tests.test_asker_access_pressed
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_asker_access_pressed
"""

from .. import agents_sources, agents_triggers, connection_scope
from ..models import Agent, AgentTrigger, AgentTurn
from .test_asker_access import AskerCase, _dns

setUpModule, tearDownModule = _dns.start, _dns.stop


class PressedByAMember(AskerCase):
    """The agent is built by the workspace owner, who may use Sentry; `other` may not."""

    def setUp(self):
        super().setUp()
        Agent.objects.filter(pk=self.row.pk).update(created_by=self.user)
        self.row.refresh_from_db()

    def trigger(self, kind, **config):
        return AgentTrigger.objects.create(agent=self.row, kind=kind, config=config, enabled=False)

    def ids(self, turn):
        actor = agents_sources.actor_of(turn)
        return set(connection_scope.usable(actor, self.project).values_list('id', flat=True))

    def pressed(self, url, body):
        self.client.force_login(self.other)
        r = self.post(url, body)
        self.assertEqual(r.status_code, 200, r.content)
        return AgentTurn.objects.get(pk=r.json()['turn_id'])

    def test_test_on_a_schedule_runs_with_the_pressers_access(self):
        t = self.trigger('schedule', prompt='Check errors', time='09:00')
        turn = self.pressed(f'/api/agents/triggers/{t.pk}/test/', {})
        self.assertEqual(agents_sources.actor_of(turn), self.other)
        self.assertNotIn(self.sentry.id, self.ids(turn))

    def test_test_on_a_webhook_runs_with_the_pressers_access(self):
        t = self.trigger('webhook', prompt='Look at {{issue}}')
        turn = self.pressed(f'/api/agents/triggers/{t.pk}/test/', {'payload': {'issue': 'x'}})
        self.assertEqual(agents_sources.actor_of(turn), self.other)
        self.assertNotIn(self.sentry.id, self.ids(turn))

    def test_run_with_runs_with_the_pressers_access(self):
        t = self.trigger('webhook', prompt='Look at {{issue}}')
        turn = self.pressed(f'/api/agents/triggers/{t.pk}/run/', {'inputs': {'issue': 'x'}})
        self.assertEqual(agents_sources.actor_of(turn), self.other)
        self.assertNotIn(self.sentry.id, self.ids(turn))

    def test_a_schedule_coming_due_still_uses_the_builders(self):
        t = self.trigger('schedule', prompt='Check errors', time='09:00')
        AgentTrigger.objects.filter(pk=t.pk).update(enabled=True)
        turn = agents_triggers.fire(t)
        self.assertIsNone(turn.sent_by)
        self.assertEqual(agents_sources.actor_of(turn), self.user)
        self.assertIn(self.sentry.id, self.ids(turn))
