"""AI Chat reads the web (`chat_web`): `web_search` and `web_fetch` are offered on every path a
turn can call tools on — Claude's, a vendor's, the subscription's — in project and workspace
chat alike; they run on our side of the loop; and "Sources consulted" lists the Web even on a
project with no connections. A server that cannot call tools is offered none.

The web is faked (`setup_core.webread.fetch`); nothing leaves this process.

    infra/scripts/backend_tests.sh devtools.tests.test_chat_web
"""

import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from llm_core.providers.base import RoundResult
from llm_core.web import Web
from setup_core.webread import Page

from .. import api, chat_vendor_rounds, chat_web, subscription_llm
from .test_attachments import AttachmentChatBase
from .test_chat_usage_rounds import _Round, _usage

MODEL = 'claude-haiku-4-5-20251001'
PAGE = Page('https://docs.example.com/install', 200, 'Run make dev.', False)


def _fetch(url, *, max_chars, user_agent='varic'):
    return PAGE


def _fake_web(**kw):
    return Web(fetch=lambda url, *, max_chars: PAGE, **kw)


class _Claude:
    """Round 1 reads a page; round 2 answers. Records what each round was offered."""

    def __init__(self, call='web_fetch', args=None):
        self.seen = []
        self.call = SimpleNamespace(
            type='tool_use', id='t1', name=call, input=args or {'url': PAGE.url}
        )

    def stream(self, **kw):
        self.seen.append(kw)
        if len(self.seen) == 1:
            return _Round([self.call], '', 'tool_use', _usage(10, 5, 0, 0))
        text = SimpleNamespace(type='text', text='Run make dev.')
        return _Round([text], 'Run make dev.', 'end_turn', _usage(10, 5, 0, 0))


def _frames(resp):
    body = b''.join(resp.streaming_content).decode()
    return [json.loads(line[6:]) for line in body.split('\n\n') if line.startswith('data: ')]


@override_settings(VARIC_SEARXNG_URL='')
class ChatWebTools(AttachmentChatBase):
    def turn(self, url, claude):
        client = SimpleNamespace(
            messages=SimpleNamespace(stream=claude.stream, create=claude.stream)
        )
        with (
            patch('devtools.api._resolve_anthropic_key', return_value='test-key'),
            patch('devtools.chat_workspace.claude_key', return_value='test-key'),
            patch('llm_core.vendor_http.anthropic_client', return_value=client),
            patch('setup_core.webread.fetch', side_effect=_fetch),
        ):
            resp = self.client.post(
                url, {'message': 'how do I install it?', 'model': MODEL},
                content_type='application/json',
            )  # fmt: skip
            self.assertEqual(resp.status_code, 200, b'' if resp.streaming else resp.content)
            return _frames(resp)

    def test_a_turn_with_no_sources_still_reports_the_web(self):
        claude = _Claude()
        got = self.turn(f'/api/devtools/chat/stream/?project_id={self.project.id}', claude)
        offered = [t['name'] for t in claude.seen[0]['tools']]
        self.assertIn('web_search', offered)
        self.assertIn('web_fetch', offered)
        self.assertEqual(len(offered), len(set(offered)))
        result = claude.seen[1]['messages'][-1]['content'][0]['content']
        self.assertTrue(result.startswith('<<web page https://docs.example.com/install'), result)
        self.assertIn({'status': 'Reading docs.example.com...'}, got)
        sources = got[-1]['sources']
        self.assertEqual(sources['used'], ['Web'])
        self.assertEqual([c['tool'] for c in sources['calls']], ['read docs.example.com'])

    def test_workspace_chat_is_offered_the_web_too(self):
        claude = _Claude('web_search', {'queries': ['varic']})
        got = self.turn(
            f'/api/devtools/workspaces/{self.project.workspace_id}/chat/stream/', claude
        )
        self.assertIn('web_search', [t['name'] for t in claude.seen[0]['tools']])
        result = claude.seen[1]['messages'][-1]['content'][0]['content']
        self.assertTrue(result.startswith('[unavailable] Web search is not available here'), result)
        self.assertIn({'status': 'Searching the web...'}, got)


class TheOtherPaths(SimpleTestCase):
    def test_the_vendor_loop_runs_web_tools_on_its_own_side(self):
        rounds = [
            RoundResult('', [{'id': 'c1', 'name': 'web_fetch', 'input': {'url': PAGE.url}}], 'tool_use', 'm'),
            RoundResult('Run make dev.', [], 'stop', 'm'),
        ]  # fmt: skip
        web = _fake_web()
        reader = SimpleNamespace(offline=False, box_name='b', prefetch=lambda calls: None)
        with (
            patch.object(chat_vendor_rounds.vendor_tools, 'tool_round', side_effect=rounds),
            patch.object(chat_vendor_rounds, 'applies_effort', return_value=True),
        ):
            gen = chat_vendor_rounds.run_rounds(
                'openai', 'gpt-x', 'k', [{'role': 'user', 'content': 'q'}], system='s',
                reader=reader, tools=chat_web.offer([], web), web=web,
            )  # fmt: skip
            try:
                while True:
                    next(gen)
            except StopIteration as done:
                self.assertEqual(done.value[0], 'Run make dev.')
        self.assertEqual(web.names(), ['Web'])

    def test_the_subscription_hands_the_web_to_the_same_executor(self):
        web = _fake_web()
        captured = {}

        def tools(defs, execute, on_call, cap):
            captured['defs'], captured['execute'] = defs, execute

        def turn(*a, **kw):
            captured['text'] = captured['execute']('web_fetch', {'url': PAGE.url})
            return SimpleNamespace(text='ok', tokens_input=1, tokens_output=1)
            yield

        with (
            patch.object(subscription_llm, 'ReaderTools', side_effect=tools),
            patch.object(subscription_llm, '_turn', side_effect=turn),
        ):
            subscription_llm.drain(subscription_llm.run_rounds(
                'tok', 'claude-x', [], project=None, system='s', reader=None,
                tools=chat_web.offer([], web), slot=None, web=web,
            ))  # fmt: skip
        self.assertIn('web_fetch', [d['name'] for d in captured['defs']])
        self.assertIn('Run make dev.', captured['text'])
        self.assertEqual(web.names(), ['Web'])

    def test_offer_never_names_a_tool_twice(self):
        web = _fake_web()
        once = chat_web.offer([{'name': 'read_file'}], web)
        self.assertEqual([t['name'] for t in chat_web.offer(once, web)], ['read_file', 'web_search', 'web_fetch'])  # fmt: skip

    def test_status_text(self):
        self.assertEqual(
            api._tool_status_text('web_search', {'queries': ['x']}), 'Searching the web...'
        )
        self.assertEqual(api._tool_status_text('web_fetch', {'url': 'https://A.test/x?q=1'}), 'Reading a.test...')  # fmt: skip
        self.assertEqual(api._tool_status_text('web_fetch', {}), 'Reading a web page...')

    def test_execute_routes_to_the_turns_web_and_unknown_tools_stay_unknown(self):
        web = _fake_web()
        text = api._execute_tool('web_fetch', {'url': PAGE.url}, web=web)
        self.assertIn('Run make dev.', text)
        self.assertEqual(len(web.calls), 1)
        self.assertTrue(api._execute_tool('web_crawl', {}).startswith('[error] Unknown tool'))
