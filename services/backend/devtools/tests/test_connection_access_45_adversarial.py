"""Adversarial: ways a person still reads what a limited connection returned when they may not
use it (steps 4 and 5). Each test names one hole; it FAILS while the hole is open. The MCP
server and the model rounds are faked; the rows, the seam, the routes and the box door are real.

    infra/scripts/backend_tests.sh devtools.tests.test_connection_access_45_adversarial
"""

from unittest import mock

from django.test import tag

from agentbuilder.models import Connection

from .. import agents_jobs, agents_memory, agents_recall, agents_review
from ..factories import public_dns
from ..models import (
    AgentStep,
    AgentTrigger,
    AgentTurn,
    DevToolsAttachment,
    DevToolsConversation,
    DevToolsMessage,
)
from .test_chat_github_source import _answer
from .test_cloud_agents import _bearer
from .test_connection_access import _Chat
from .test_connection_hiding import SECRET, _Hiding
from .test_connection_hiding_chat import _Shared, dialled, stamp

_dns = public_dns()
setUpModule, tearDownModule = _dns.start, _dns.stop

ADD = {'target': 'memory', 'action': 'add', 'content': 'Checkout is failing'}


class _Box(_Hiding):
    """`self.used`: `granted`'s finished turn in chat 7 that read Linear (person-only, not given
    to the agent). `other` may not use Linear."""

    def spec_for(self, user, prompt='and now?'):
        AgentTurn.objects.filter(agent=self.row, status__in=['queued', 'running']).delete()
        self.client.force_login(user)
        self.turn(prompt, session=self.session)
        self.work = self.claim()
        r = self.client.get(f'/api/devtools/host/work/{self.work}/agent/', **_bearer(self.box))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()


class ResumedSessionsAndHistory(_Box):
    def test_a_turn_by_someone_who_may_not_see_the_past_is_not_resumed_in_the_native_session(self):
        # host_agent/agent_unit.py resumes the chat's native CLI session unless spec['fresh'];
        # that session holds the earlier turn's raw source_call results and answer, so the
        # masked `history` is never read and `other`'s model sees Linear's data.
        spec = self.spec_for(self.other)
        self.assertNotIn(SECRET, str(spec['history']))  # the mask holds for a fresh session...
        self.assertTrue(spec['fresh'], 'a resumable session hands other the hidden answer')

    def test_an_answer_built_on_a_hidden_answer_in_history_carries_its_stamp(self):
        spec = self.spec_for(self.granted)
        self.assertIn(SECRET, str(spec['history']))  # granted may use Linear: fed raw, rightly
        self.finish(self.work, final=f'As I said: {SECRET}')
        later = AgentTurn.objects.get(work_id=self.work)
        self.assertEqual(later.final_text, f'As I said: {SECRET}')
        got = self.read(self.other, later)
        self.assertNotIn(SECRET, got['final_text'], 'turn 2 repeats Linear data, unstamped')


class RecallLaunders(_Box):
    def recalled(self):
        turn = AgentTurn.objects.create(agent=self.row, session=98, prompt='what did you find?',
                                        sent_by=self.granted, status='running')  # fmt: skip
        read = agents_recall.tool(turn, 'recall', {'chat': self.session})
        self.assertIn(SECRET, read)  # granted may use Linear: read raw, rightly
        return AgentTurn.objects.get(pk=turn.pk)

    def test_a_turn_that_recalled_a_hidden_answer_is_stamped_with_it(self):
        turn = self.recalled()
        self.assertIn(self.linear.pk, turn.used_sources, 'chat 98 now holds Linear data, unstamped')

    def test_memory_cannot_be_written_after_recalling_a_person_only_answer(self):
        turn = self.recalled()
        with self.assertRaises(ValueError, msg='Linear data reaches memory, read in every chat'):
            agents_memory.tool(turn, 'memory', dict(ADD))


class JobsCarryItOut(_Box):
    def test_a_job_scheduled_from_a_chat_that_used_a_person_only_source_does_not_show_it(self):
        turn = AgentTurn.objects.create(agent=self.row, session=self.session, prompt='watch it',
                                        sent_by=self.granted, status='running')  # fmt: skip
        try:
            agents_jobs.tool(turn, 'schedule_run', {
                'action': 'add', 'when': 'every day at 09:00', 'prompt': f'Check if {SECRET} moved',
            })  # fmt: skip
        except ValueError:
            return  # refused, as memory writes are: the hole is closed
        self.client.force_login(self.other)
        listed = self.client.get('/api/agents/triggers/').json()
        self.assertNotIn(SECRET, str(listed), 'the job prompt (and every run prompt) shows it')

    def test_a_jobs_last_report_is_not_put_in_its_next_prompt_once_it_is_hidden(self):
        t = AgentTrigger.objects.create(agent=self.row, kind='schedule', config={
            'every': 3600, 'prompt': 'Report checkout', 'session': 40, 'reply_to': {},
        })  # fmt: skip
        AgentTurn.objects.create(agent=self.row, session=40, prompt='Report checkout',
                                 trigger=t, status='done', final_text=SECRET,
                                 used_sources=[self.linear.pk])  # fmt: skip
        prompt = agents_jobs.run_prompt(t)
        # The run is sender-less (through(agent)): it may not use Linear, and its prompt is
        # shown, unmasked, to every member who opens the chat.
        self.assertNotIn(SECRET, prompt or '')


class MemoryReviewSeesToolArgs(_Box):
    def test_the_review_is_not_given_a_hidden_turns_tool_arguments(self):
        AgentStep.objects.create(turn=self.used, seq=1, kind='tool_call', name='mcp__varic__source_call',
                                 payload={'id': 'c1', 'args': {'source': 'Linear', 'args': {'query': SECRET}}})  # fmt: skip
        with mock.patch.object(agents_review, 'start') as start:
            agents_review._review(self.row, self.used, AgentTurn.objects.filter(pk=self.used.pk), 5)
        prompt = start.call_args.args[1]
        self.assertNotIn(SECRET, prompt, 'masked answer, but its tool args go to memory review')


@tag('desktop')
class AiChatStamps(_Shared):
    def test_a_second_connection_of_the_same_name_is_stamped(self):
        cfg = {'transport': 'http', 'url': 'https://mcp.logs.dev/mcp'}
        Connection.objects.create(workspace=self.ws, owner=self.ann, integration='http',
                                  name='Logs', public_config=cfg)  # fmt: skip
        limited = Connection.objects.create(workspace=self.ws, owner=self.ann, integration='http',
                                            name='Logs', public_config=cfg,
                                            access=Connection.Access.RESTRICTED)  # fmt: skip
        stamped = stamp(self.ann, self.ws, dialled(self.ws, self.ann, limited))
        self.assertIn(limited.pk, stamped, "answer from the second 'Logs' is shared unstamped")

    def test_a_hidden_answers_file_is_not_served_to_someone_who_may_not_see_it(self):
        answer = self.conv.messages.get(role='assistant')
        att = DevToolsAttachment.objects.create(conversation=self.conv, message=answer,
                                                name='payroll.csv', data=SECRET.encode(),
                                                size=len(SECRET))  # fmt: skip
        r = self.b.get(f'/api/devtools/attachments/{att.id}/')
        self.assertEqual(r.status_code, 404, "the hidden answer's file downloads in full")


@tag('desktop')
class AiChatHistory(_Chat):
    def test_an_answer_built_on_a_limited_answer_earlier_in_the_chat_carries_its_stamp(self):
        conv = DevToolsConversation.objects.create(owner=self.granted, workspace=self.ws, title='t')
        DevToolsMessage.objects.create(conversation=conv, role='user', content='payroll?')
        DevToolsMessage.objects.create(conversation=conv, role='assistant', content=SECRET,
                                       sources={'used': ['Billing']},
                                       used_sources=[self.billing.pk])  # fmt: skip
        self.client.force_login(self.granted)
        _frames, rnd = self.turn([_answer(f'Again: {SECRET}')], conversation_id=str(conv.id))
        self.assertIn(SECRET, str(rnd.call_args))  # the model was fed it, rightly
        second = conv.messages.filter(role='assistant').order_by('-timestamp').first()
        self.assertIn(self.billing.pk, second.used_sources or [], 'repeats Billing, unstamped')
        conv.visibility = 'shared'
        conv.save(update_fields=['visibility'])
        self.client.force_login(self.other)
        got = self.client.get(
            f'/api/devtools/workspaces/{self.ws.id}/conversations/{conv.id}/messages/'
        ).json()
        self.assertNotIn(SECRET, str(got))
