"""DB-GATED: an agent's source-call guard where it meets the database (R777) -- its state persists
across calls of one turn, one call runs at once on the server, and a change a source refused for
its rate limit is not retried. The guard's own rules are test_agents_sources_guard.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_sources_limits"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from datetime import timedelta
from unittest import mock

from django.utils import timezone

from devtools import agents_sources_call as call_mod
from devtools import agents_sources_guard as guard
from devtools.models import AgentTurn
from devtools.tests.test_agents_sources import SourcesCase, _dns  # noqa: F401
from llm_core.sources.mcp_sdk import SourceLimited

setUpModule, tearDownModule = _dns.start, _dns.stop
ASK = {'source': 'Sentry', 'tool': 'search_issues', 'args': {'query': 'x'}}


class LimitTests(SourcesCase):
    def setUp(self):
        super().setUp()
        self.patch({'ids': None, 'change': [self.linear.id]})
        self.spec()
        self.row = AgentTurn.objects.get(agent_id=self.agent['id'])
        self.now = timezone.now()
        clock = mock.patch.object(call_mod.timezone, 'now', lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def ask(self, **given):
        self.now += timedelta(seconds=guard.REFILL_S)
        return self.call('source_call', **{**ASK, **given})

    def state(self):
        return AgentTurn.objects.get(pk=self.row.pk).source_guard

    def test_the_state_persists_across_one_turns_calls(self):
        got = [self.ask() for _ in range(5)]
        self.assertTrue(got[2]['text'].endswith('\n\n' + guard.LOOP_NOTE))
        self.assertEqual(got[4]['error'], guard.LOOP.format(n=4))
        self.assertEqual(len(self.servers['Sentry'].calls), 4)
        self.assertEqual(self.state()['calls'], 4)
        self.assertIn('search_issues', guard.tools_of(self.state(), 'Sentry', False))

    def test_a_429_holds_the_source_for_its_retry_after(self):
        self.servers['Sentry'].answers[:] = [SourceLimited('answered HTTP 429', 30)]
        self.assertEqual(self.ask()['error'], 'Sentry is limiting requests; try again in 30 s.')
        self.assertEqual(self.ask()['error'], 'Sentry is limiting requests; try again in 25 s.')
        self.assertEqual(len(self.servers['Sentry'].calls), 1)

    def test_a_429_at_the_handshake_holds_the_source_for_its_retry_after(self):
        async def limited():
            raise SourceLimited('answered HTTP 429', 30)

        self.servers['Sentry'].open = limited
        self.assertEqual(self.ask()['error'], 'Sentry is limiting requests; try again in 30 s.')
        self.assertEqual(self.ask()['error'], 'Sentry is limiting requests; try again in 25 s.')
        self.assertEqual(self.dialled, ['Sentry'])

    def test_a_rate_limited_change_is_not_retried(self):
        self.servers['Linear'].answers[:] = [SourceLimited('answered HTTP 429')]
        got = self.call('source_change', source='Linear', tool='update_issue', args={'id': 1})
        self.assertIn('Linear is limiting requests', got['error'])
        self.assertEqual(self.servers['Linear'].calls, [('update_issue', {'id': 1})])

    def test_a_call_holds_the_server_slot_until_it_answers(self):
        seen, real = [], call_mod._dial

        def held(*a):
            seen.append(AgentTurn.objects.get(pk=self.row.pk).source_busy_at)
            return real(*a)

        with mock.patch.object(call_mod, '_dial', held):
            self.ask()
        self.assertEqual(seen, [self.now])
        self.assertIsNone(AgentTurn.objects.get(pk=self.row.pk).source_busy_at)

    def busy_elsewhere(self, desktop):
        other = self.elsewhere('Other')
        AgentTurn.objects.create(agent_id=other['id'], session=1, prompt='p', status='running',
                                 source_busy_at=self.now)  # fmt: skip
        p = mock.patch.object(call_mod.local_box, 'on_this_computer', return_value=desktop)
        p.start()
        self.addCleanup(p.stop)

    def test_hosted_another_turns_call_holds_the_server_until_it_is_stale(self):
        self.busy_elsewhere(desktop=False)
        self.assertEqual(self.ask()['error'], call_mod.SERVER_BUSY)
        self.now += call_mod.STALE
        self.assertIn('text', self.ask())

    def test_the_desktop_has_no_server_wide_cap(self):
        self.busy_elsewhere(desktop=True)
        self.assertIn('text', self.ask())
