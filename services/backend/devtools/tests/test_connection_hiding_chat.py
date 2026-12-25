"""A shared AI Chat answer that read a limited connection is not shown to a teammate who may not
use it, and a copy carries the sentence saying so; its author sees all of their own chat.

    infra/scripts/backend_tests.sh devtools.tests.test_connection_hiding_chat
"""

from unittest import mock

from django.test import SimpleTestCase, tag

from agentbuilder.models import Connection
from integrations.database import chat_tool
from llm_core import sources as sources_mod
from llm_core.sources.loop_thread import SyncSession

from .. import chat_sources, hidden_words
from ..factories import public_dns
from ..models import DevToolsConversation, DevToolsMessage
from .test_agents_sources import _Server
from .test_chat_privacy import API, _Two

_dns = public_dns()
setUpModule, tearDownModule = _dns.start, _dns.stop

SECRET = 'Payroll total is 1,234,567'
#: Byte for byte the screen's (apps/frontend/test/connection_hidden.test.mjs).
SCREEN = "This answer used Sentry and Linear, which are limited to chosen people, so it isn't shown to you."  # fmt: skip


def dialled(ws, actor, connection):
    """A chat turn's runtime that called one tool of `connection`, under the name it was offered."""
    sources, _ = chat_sources.resolve(None, None, ws, renew=False, actor=actor)
    dial = lambda source, loop: SyncSession(_Server(source['name']), loop)  # noqa: E731
    runtime = sources_mod.build(
        sources, sources_mod.caps({}), lambda _e: None, dial=dial, read_only=True
    )
    name = next(s['name'] for s in sources if str(s['id']) == str(connection.pk))
    wire = next(t['name'] for t in runtime.tools() if t['source'] == name and 'search' in t['name'])
    runtime.call(wire, {'query': 'x'})
    runtime.close()
    return runtime


def queried(ws, actor, ticked, name):
    """A chat turn's databases, `ticked` alone selected, after one query naming `name`."""
    dbs = chat_sources.databases_for(None, {str(c.pk) for c in ticked}, ws, actor=actor)
    with mock.patch.object(chat_tool, '_backend') as backend:
        backend.return_value.fetch.return_value = {'rows': [], 'read_only': True}
        dbs.run({'connection': name, 'sql': 'select 1'})
    return dbs


def stamp(owner, ws, runtime=None, database=None):
    """What a new chat's first answer is stamped with."""
    conv = DevToolsConversation.objects.create(owner=owner, workspace=ws, title='t')
    return chat_sources.stamp(conv, runtime, database)


class _Shared(_Two):
    """Payroll is limited to chosen people and nobody is chosen: Ann owns the workspace, so she
    may use it; Bob may not. Ann's shared chat has an answer that read it."""

    def setUp(self):
        super().setUp()
        self.payroll = Connection.objects.create(
            workspace=self.ws, owner=self.ann, integration='database', name='Payroll',
            access=Connection.Access.RESTRICTED,
        )  # fmt: skip
        self.conv = DevToolsConversation.objects.create(
            owner=self.ann, workspace=self.ws, title='t', visibility='shared'
        )
        DevToolsMessage.objects.create(conversation=self.conv, role='user', content='payroll?')
        DevToolsMessage.objects.create(
            conversation=self.conv, role='assistant', content=SECRET,
            sources={'used': ['Payroll']}, used_sources=[self.payroll.pk],
        )  # fmt: skip

    def messages(self, client):
        r = self._ws(client, 'get', self.conv, 'messages/')
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()['messages']


@tag('desktop')
class ReadingASharedChat(_Shared):
    def test_a_teammate_who_may_not_use_it_gets_the_question_and_not_the_answer(self):
        user, answer = self.messages(self.b)
        self.assertEqual(user['content'], 'payroll?')
        self.assertEqual((answer['content'], answer['sources'], answer['hidden_by']), ('', None, ['Payroll']))  # fmt: skip
        rows = self.b.get(f'{API}/workspaces/{self.ws.id}/conversations/').json()
        self.assertNotIn(SECRET, str(rows))

    def test_its_author_sees_all_of_it(self):
        answer = self.messages(self.a)[1]
        self.assertEqual((answer['content'], answer['hidden_by']), (SECRET, []))

    def test_a_copy_carries_the_sentence_not_the_answer(self):
        r = self._ws(self.b, 'post', self.conv, 'copy/')
        copy = DevToolsConversation.objects.get(id=r.json()['id'])
        answer = copy.messages.get(role='assistant')
        self.assertEqual(answer.content, hidden_words.answer(['Payroll']))
        self.assertEqual((answer.sources, answer.used_sources), (None, []))
        self.assertNotIn(SECRET, str(self._ws(self.b, 'get', copy, 'messages/').json()))

    def test_an_answer_is_stamped_with_the_rows_it_dialled(self):
        dbs = queried(self.ws, self.ann, [self.payroll], 'Payroll')
        self.assertEqual(stamp(self.ann, self.ws, None, dbs), [self.payroll.pk])
        self.assertEqual(stamp(self.ann, self.ws), [])

    def test_an_answer_carries_what_the_chat_s_earlier_answers_read(self):
        self.assertEqual(chat_sources.stamp(self.conv), [self.payroll.pk])


class TheSentence(SimpleTestCase):
    def test_it_matches_the_screens_byte_for_byte(self):
        self.assertEqual(hidden_words.answer(['Sentry', 'Linear']), SCREEN)

    def test_names_are_listed_as_the_screen_lists_them(self):
        lists = [
            hidden_words.name_list(n) for n in (['A'], ['A', 'B'], ['A', 'B', 'C'], list('ABCDE'))
        ]
        self.assertEqual(lists, ['A', 'A and B', 'A, B and C', 'A, B and 3 more'])

    def test_no_sentence_names_the_mechanics(self):
        said = ' '.join([hidden_words.answer(['X']), hidden_words.left_out(['X']),
                         hidden_words.not_saved(['X']), hidden_words.OUTCOME]).lower()  # fmt: skip
        for word in ('grant', 'restricted', 'acl', 'redacted', 'permission'):
            self.assertNotIn(word, said)
