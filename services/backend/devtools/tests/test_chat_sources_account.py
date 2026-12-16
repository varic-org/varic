"""THE ACCOUNT OF WHAT THE SOURCES DID — persisted, and complete (R410, cloud plane).

DB-GATED: Django TestCases needing the Postgres `db` host.
Run: infra/scripts/backend_tests.sh devtools.tests.test_chat_sources_account

The cloud twin of `orchestrator/tests/test_chat_sources_account.py`, pinning the same two
things, because the two planes are read side by side and an account that is richer on one
of them is a difference the reader would have to discover:

  1. THE ACCOUNT SURVIVES A RELOAD — it rode the done frame and nothing stored it, so the
     line died on refresh. It now has its own column on the message it belongs to, and NULL
     there means "this turn had no sources", the same sentence the absent frame key says.
  2. THE REFUSAL REACHES THE READER — a withheld destructive tool and a dropped server were
     told to the MODEL (`facts.brief`) and to the LOG, and to nobody else.

And the empty case: a turn with nothing to report emits `{'used': [...]}` and not one key
more, so every client reading today's frame is untouched.
"""

from ..factories import project_connections
from ..models import DevToolsMessage
from .test_chat_sources import _CloudSourced, _Runtime

WITHHELD = 'the server marks it destructive and this turn is read-only'


class _TalkativeRuntime(_Runtime):
    """A turn that actually did something: one of the two servers dropped mid-turn, one
    destructive tool withheld, two calls made."""

    def __init__(self, sources):
        super().__init__(sources)
        self._names = ['logs']

    def unreached(self):
        return [{'name': 'metrics', 'reason': 'did not answer 3 calls in a row'}]

    def refused(self):
        return [{'name': 'logs__delete_issue', 'reason': WITHHELD}]

    def call_log(self):
        return [
            {'source': 'logs', 'tool': 'search', 'ms': 412},
            {'source': 'logs', 'tool': 'search', 'ms': 88},
        ]


class _Account(_CloudSourced):
    """The reload reader. No tests of its own."""

    def _stored(self, conv_id, message_id):
        r = self.client.get(
            f'/api/devtools/conversations/{conv_id}/messages/?project_id={self.project.id}'
        )
        self.assertEqual(r.status_code, 200, r.content[:300])
        rows = [m for m in r.json()['messages'] if m['id'] == message_id]
        self.assertEqual(len(rows), 1, 'the assistant message is not in the transcript')
        return rows[0]


class TheAccountCarriesEverythingThatHappened(_Account):
    def _build(self, sources, caps, emit, not_reached=(), **kw):
        runtime = _TalkativeRuntime(sources)
        self.built.append((sources, runtime))
        return runtime

    def _account(self):
        resp, _round = self._turn()
        return self._frames(resp)[-1]

    def test_a_withheld_destructive_tool_is_in_the_account_by_name_with_its_reason(self):
        done = self._account()
        self.assertEqual(
            done['sources']['refused'], [{'name': 'logs__delete_issue', 'reason': WITHHELD}]
        )

    def test_an_unreachable_server_appears_rather_than_vanishing(self):
        done = self._account()
        self.assertEqual(done['sources']['used'], ['logs'], 'a dropped server is not `used`')
        self.assertEqual(
            done['sources']['unreached'],
            [{'name': 'metrics', 'reason': 'did not answer 3 calls in a row'}],
        )

    def test_what_each_source_was_asked_rides_the_account(self):
        self.assertEqual(
            self._account()['sources']['calls'],
            [
                {'source': 'logs', 'tool': 'search', 'ms': 412},
                {'source': 'logs', 'tool': 'search', 'ms': 88},
            ],
        )

    def test_the_whole_account_survives_a_reload(self):
        done = self._account()
        self.assertEqual(
            self._stored(done['conversation_id'], done['message_id'])['sources'], done['sources']
        )


class ATurnWithNothingToReportIsUnchanged(_Account):
    def test_the_frame_carries_used_and_not_one_key_more(self):
        resp, _round = self._turn()
        self.assertEqual(
            self._frames(resp)[-1]['sources'], {'used': []}
        )  # offered, never called: not consulted

    def test_and_that_is_what_is_stored(self):
        resp, _round = self._turn()
        done = self._frames(resp)[-1]
        self.assertEqual(
            self._stored(done['conversation_id'], done['message_id'])['sources'],
            {'used': []},
        )

    def test_an_unticked_send_stores_the_empty_account_not_nothing(self):
        """`{'used': []}` and NULL are different sentences: "you have sources and this turn
        consulted none" versus "this turn had no sources at all"."""
        resp, _round = self._turn(sources=[])
        done = self._frames(resp)[-1]
        self.assertEqual(done['sources'], {'used': []})
        self.assertEqual(
            self._stored(done['conversation_id'], done['message_id'])['sources'], {'used': []}
        )


class _Block:
    type = 'text'

    def __init__(self, text):
        self.text = text


class _FakeMessages:
    def create(self, **kw):
        return type(
            'R',
            (),
            {
                'content': [_Block('42 users.')],
                'usage': type('U', (), {'input_tokens': 10, 'output_tokens': 2})(),
            },
        )()


class _FakeClient:
    messages = _FakeMessages()


class AProjectWithNoConnectionsStoresNothing(_CloudSourced):
    def test_the_row_carries_no_account_and_the_frame_no_key(self):

        project_connections(self.project).delete()
        resp, _round = self._turn()
        done = self._frames(resp)[-1]
        self.assertNotIn('sources', done)
        self.assertIsNone(DevToolsMessage.objects.get(id=done['message_id']).sources)


class TheWebOnAProjectWithNoConnections(_CloudSourced):
    def test_a_page_read_is_an_account_naming_the_web(self):
        from llm_core.web import Web
        from setup_core.webread import Page

        from .. import chat_sources

        page = Page('https://docs.example.com/a', 200, 'x', False)
        web = Web(fetch=lambda url, *, max_chars: page)
        self.assertIsNone(chat_sources.account(None, None, web=web))
        web.run('web_fetch', {'url': page.url})
        got = chat_sources.account(None, None, web=web)
        self.assertEqual(got['used'], ['Web'])
        self.assertEqual(got['calls'][0]['source'], 'Web')
