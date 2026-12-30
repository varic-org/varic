"""What an agent turn returned from a limited connection is shown to, and fed back for, only
someone who may use it now: the screens, the stream, chat search, approvals, the model's own
history, recall, memory review, job reports, memory writes and the usage table. The MCP server
is faked; the rows, the seam, the routes and the box door are real.

    infra/scripts/backend_tests.sh devtools.tests.test_connection_hiding
"""

from unittest import mock

from django.utils import timezone

from agentbuilder.models import Connection

from .. import (
    agent_usage,
    agents_jobs,
    agents_memory,
    agents_recall,
    agents_review,
    agents_sources_call,
    hidden_words,
)
from ..api import agents_turns
from ..factories import public_dns
from ..models import Agent, AgentStep, AgentTurn
from .test_agents_sources import SourcesCase
from .test_connection_access import member, restrict

_dns = public_dns()
setUpModule, tearDownModule = _dns.start, _dns.stop

SECRET = 'Error rate SECRET-42 in checkout'


class _Hiding(SourcesCase):
    """Linear is limited to `granted`; Sentry is open to everyone. A turn `granted` sent used
    Linear, which `other` may not use."""

    def setUp(self):
        super().setUp()
        ws = self.project.workspace
        self.granted, self.grant_of = member(ws, 'granted')
        self.other, _ = member(ws, 'other')
        restrict(self.linear, self.grant_of)
        self.row = Agent.objects.get(pk=self.agent['id'])
        self.session = 7
        self.used = self.done(self.linear, SECRET, sent_by=self.granted)

    def done(self, conn, text, session=None, **kw):
        return AgentTurn.objects.create(
            agent=self.row, session=session or self.session, prompt='how is checkout?',
            status='done', final_text=text, used_sources=[conn.pk] if conn else [],
            ended_at=timezone.now(), **kw,
        )  # fmt: skip

    def read(self, user, turn=None):
        self.client.force_login(user)
        return self.client.get(f'/api/agents/turns/{(turn or self.used).pk}/').json()


class StampingTheTurn(_Hiding):
    def test_a_call_stamps_the_connection_before_the_dial(self):
        self.client.force_login(self.granted)
        self.spec()
        turn = AgentTurn.objects.get(work_id=self.work)
        seen = []
        real = agents_sources_call._dial

        def dial(*a, **k):
            seen.append(AgentTurn.objects.get(pk=turn.pk).used_sources)
            return real(*a, **k)

        with mock.patch.object(agents_sources_call, '_dial', dial):
            self.call('source_call', source='Linear', tool='search_issues', args={'query': 'x'})
        self.assertEqual(seen, [[self.linear.pk]])

    def test_a_refused_call_is_stamped_too(self):
        self.client.force_login(self.granted)
        self.spec()
        turn = AgentTurn.objects.get(work_id=self.work)
        with mock.patch.object(agents_sources_call, 'admit', lambda state, call, now: (state, 'Too many calls.')):  # fmt: skip
            got = self.call(
                'source_call', source='Linear', tool='search_issues', args={'query': 'x'}
            )
        self.assertIn('Too many calls.', got['error'])
        self.assertEqual(AgentTurn.objects.get(pk=turn.pk).used_sources, [self.linear.pk])
        self.assertEqual(self.dialled, [])


class WhatAViewerIsSent(_Hiding):
    def test_someone_who_may_not_use_it_gets_the_prompt_and_status_only(self):
        AgentStep.objects.create(turn=self.used, seq=1, kind='model_text', payload={'text': SECRET})
        got = self.read(self.other)
        self.assertEqual(
            (got['hidden_by'], got['final_text'], got['error']), (['Linear'], '', None)
        )
        self.assertEqual((got['prompt'], got['status']), ('how is checkout?', 'done'))
        steps = self.client.get(f'/api/agents/turns/{self.used.pk}/steps/').json()
        self.assertEqual(steps, {'turn_status': 'done', 'steps': [], 'hidden_by': ['Linear']})
        listed = self.client.get(f'/api/agents/{self.row.pk}/turns/').json()
        self.assertNotIn(SECRET, str(listed))
        card = self.client.get(f'/api/agents/{self.row.pk}/').json()
        self.assertEqual(card['last_turn']['hidden_by'], ['Linear'])
        self.assertNotIn(SECRET, str(card))

    def test_a_turn_that_used_only_open_sources_shows_to_everyone(self):
        turn = self.done(self.sentry, SECRET)
        self.assertEqual(self.read(self.other, turn)['final_text'], SECRET)

    def test_a_chosen_person_sees_it_until_their_access_is_taken_away(self):
        self.assertEqual(self.read(self.granted)['final_text'], SECRET)
        self.grant_of.connection_grants.all().delete()
        self.assertEqual(self.read(self.granted)['hidden_by'], ['Linear'])

    def test_a_deleted_connection_hides_nothing(self):
        self.linear.delete()
        self.assertEqual(self.read(self.other)['final_text'], SECRET)

    def test_a_turn_with_no_stamp_shows(self):
        old = self.done(None, 'old answer')
        got = self.read(self.other, old)
        self.assertEqual((got['final_text'], got['hidden_by']), ('old answer', []))

    def test_the_stream_sends_no_steps_or_text_once_hidden(self):
        AgentTurn.objects.filter(pk=self.used.pk).update(status='running', live=SECRET)
        self.client.force_login(self.other)
        with mock.patch.object(agents_turns, 'STREAM_S', 0.05), mock.patch.object(agents_turns, 'TICK_S', 0.01):  # fmt: skip
            r = self.client.get(f'/api/agents/turns/{self.used.pk}/stream/')
            body = b''.join(r.streaming_content).decode()
        self.assertNotIn(SECRET, body)
        self.assertNotIn('event: live', body)
        self.assertEqual(body.count('"hidden_by": ["Linear"]'), 1)

    def test_chat_search_does_not_match_hidden_text_and_the_row_hides_the_answer(self):
        self.client.force_login(self.other)
        url = f'/api/agents/{self.row.pk}/sessions/'
        self.assertEqual(self.client.get(url, {'q': 'SECRET-42'}).json(), [])
        row = self.client.get(url, {'q': 'checkout?'}).json()[0]
        self.assertEqual((row['answer'], row['hidden_by']), ('', ['Linear']))
        self.client.force_login(self.granted)
        self.assertEqual(len(self.client.get(url, {'q': 'SECRET-42'}).json()), 1)

    def test_an_approval_in_a_hidden_turn_cannot_be_answered(self):
        AgentTurn.objects.filter(pk=self.used.pk).update(status='running')
        AgentStep.objects.create(turn=self.used, seq=1, kind='approval', payload={'id': 'ap-1'})
        self.client.force_login(self.other)
        r = self.post('/api/agents/approvals/ap-1/', {'decision': 'allow'})
        self.assertEqual(r.status_code, 404, r.content)
        self.assertEqual(self.read(self.other)['waiting'], True)

    def test_the_usage_table_says_the_answer_is_not_shown(self):
        agent_usage.record(self.used, True)
        for user, want in ((self.other, hidden_words.OUTCOME), (self.granted, SECRET)):
            self.client.force_login(user)
            r = self.client.get(f'/api/agents/{self.row.pk}/usage/').json()
            self.assertEqual(r['recent'][0]['outcome'], want, user.username)


class WhatTheModelIsFed(_Hiding):
    LEFT = hidden_words.left_out(['Linear'])

    def asked_by(self, user, session=None):
        return AgentTurn.objects.create(agent=self.row, session=session or self.session,
                                        prompt='and now?', sent_by=user)  # fmt: skip

    def test_history_replay_leaves_the_answer_out_for_someone_who_may_not_use_it(self):
        for user, want in ((self.other, self.LEFT), (self.granted, SECRET)):
            AgentTurn.objects.filter(agent=self.row, status__in=['queued', 'running']).delete()
            self.client.force_login(user)
            self.turn('and now?', session=self.session)
            work = self.claim()
            from .test_cloud_agents import _bearer

            spec = self.client.get(f'/api/devtools/host/work/{work}/agent/', **_bearer(self.box))
            self.assertEqual(spec.json()['history'][0]['final_text'], want, user.username)

    def test_recall_neither_matches_nor_reads_it(self):
        turn = self.asked_by(self.other, session=99)
        found = agents_recall.tool(turn, 'recall', {'query': 'SECRET-42'})
        self.assertIn('Nothing in your chats says', found)
        read = agents_recall.tool(turn, 'recall', {'chat': self.session})
        self.assertNotIn(SECRET, read)
        self.assertIn(self.LEFT, read)
        mine = self.asked_by(self.granted, session=98)
        self.assertIn(SECRET, agents_recall.tool(mine, 'recall', {'chat': self.session}))

    def test_memory_review_is_given_only_what_everyone_may_see(self):
        with mock.patch.object(agents_review, 'start') as start:
            span = AgentTurn.objects.filter(pk=self.used.pk)
            agents_review._review(self.row, self.used, span, 5)
        prompt = start.call_args.args[1]
        self.assertNotIn(SECRET, prompt)
        self.assertIn(self.LEFT, prompt)

    def test_a_job_report_is_left_out_for_someone_who_may_not_use_it(self):
        AgentTurn.objects.filter(pk=self.used.pk).update(origin='Job 3 reported')
        asked = self.asked_by(self.other)
        self.assertIn(self.LEFT, agents_jobs.unseen_reports(asked))
        asked.delete()
        self.assertIn(SECRET, agents_jobs.unseen_reports(self.asked_by(self.granted)))

    def test_a_copied_job_report_carries_what_its_run_dialled(self):
        from .. import agents_inbox

        note = agents_inbox.note(
            self.row, 3, 'report', SECRET, 'Job 3 reported', {}, [self.linear.pk]
        )
        self.assertEqual(self.read(self.other, note)['hidden_by'], ['Linear'])


class MemoryWrites(_Hiding):
    ADD = {'target': 'memory', 'action': 'add', 'content': 'Checkout is failing'}

    def test_a_chat_that_used_a_person_only_connection_saves_nothing(self):
        turn = AgentTurn.objects.create(agent=self.row, session=self.session, prompt='remember it',
                                        sent_by=self.granted, status='running')  # fmt: skip
        with self.assertRaises(ValueError) as said:
            agents_memory.tool(turn, 'memory', dict(self.ADD))
        self.assertEqual(str(said.exception), hidden_words.not_saved(['Linear']))
        self.assertFalse(Agent.objects.get(pk=self.row.pk).memory)

    def test_one_that_used_only_open_sources_may_save(self):
        turn = AgentTurn.objects.create(agent=self.row, session=50, prompt='remember it',
                                        sent_by=self.granted, status='running',
                                        used_sources=[self.sentry.pk])  # fmt: skip
        agents_memory.tool(turn, 'memory', dict(self.ADD))
        self.assertIn('Checkout is failing', str(Agent.objects.get(pk=self.row.pk).memory))

    def test_opening_the_connection_to_everyone_lets_it_save(self):
        Connection.objects.filter(pk=self.linear.pk).update(access=Connection.Access.EVERYONE)
        turn = AgentTurn.objects.create(agent=self.row, session=self.session, prompt='x',
                                        sent_by=self.granted, status='running')  # fmt: skip
        agents_memory.tool(turn, 'memory', dict(self.ADD))
        self.assertIn('Checkout is failing', str(Agent.objects.get(pk=self.row.pk).memory))
