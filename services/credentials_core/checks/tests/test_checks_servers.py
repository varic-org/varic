"""Test server against fake model servers: what a person sees for each kind of server.

Run from services/:
    python -m unittest credentials_core.checks.tests.test_checks_servers -v

Every server here is a `FakeServer` behind httpx's `MockTransport` — no request leaves the
process. Each trait is one real way a server breaks Varic (spec §8).
"""

import json
import unittest

import httpx

from credentials_core import checks, serverprobe
from credentials_core.checks.fake_servers_harness import KEY, FakeServer, serving

LOCAL = 'http://localhost:11434'


def run(fake, *, secret='', model='', url=LOCAL, private_ok=True):
    with serving(fake):
        ctx = checks.Ctx(url, secret, private_ok=private_ok, kit=checks.plain(), model=model)
        return checks.run(ctx)


def rows(report):
    return {r['id']: r for r in report['rows']}


class AHealthyServer(unittest.TestCase):
    def test_every_check_passes_on_either_wire(self):
        for fake in (FakeServer(), FakeServer(messages=False)):
            with self.subTest(messages=fake.messages):
                report = run(fake)
                failing = {
                    i: r['status'] for i, r in rows(report).items() if r['status'] != 'passed'
                }
                self.assertEqual(failing, {})
                self.assertEqual(report['verdict'], checks.READY)
                self.assertEqual(report['blocking'], [])

    def test_the_rows_come_in_the_spec_order_with_tiers(self):
        report = run(FakeServer())
        self.assertEqual(len(report['rows']), 24)
        self.assertEqual(report['rows'][0]['id'], 'reachable')
        self.assertEqual(report['rows'][-1]['id'], 'instructions')
        tiers = [r['tier'] for r in report['rows']]
        self.assertEqual(tiers.count('required'), 12)
        self.assertEqual(tiers.count('optional'), 3)

    def test_multi_case_checks_report_n_of_3(self):
        r = rows(run(FakeServer()))['tool_choice']
        self.assertEqual((r['passed'], r['total']), (3, 3))
        self.assertEqual(len(r['cases']), 3)

    def test_the_tool_answer_is_the_tested_models(self):
        legacy = run(FakeServer())['legacy']
        self.assertTrue(legacy['ok'])
        self.assertEqual(legacy['tool_support'], serverprobe.TOOLS)
        self.assertEqual(legacy['compat']['models']['qwen3:8b']['window'], 32_768)

    def test_a_keyed_server_with_the_right_key_passes(self):
        self.assertEqual(run(FakeServer(key=KEY), secret=KEY)['verdict'], checks.READY)


class ToolCallsWrittenAsProse(unittest.TestCase):
    def test_it_is_not_ready_and_names_the_tool_checks(self):
        report = run(FakeServer(tools='prose'))
        self.assertEqual(report['verdict'], checks.NOT_READY)
        self.assertIn('tool_call', report['blocking'])
        self.assertIn('agent_path', report['blocking'])
        r = rows(report)['tool_call']
        self.assertEqual(r['reason'], 'The model wrote the call as text instead of making one.')
        # The evidence shows the prose call it wrote.
        self.assertIn('read_file', r['requests'][0]['got'])

    def test_the_stored_tool_answer_is_no_tools(self):
        self.assertEqual(run(FakeServer(tools='prose'))['legacy']['tool_support'], 'no-tools')


class AModelThatIgnoresTools(unittest.TestCase):
    def test_tool_call_fails_and_no_tool_needed_passes(self):
        r = rows(run(FakeServer(tools='none')))
        self.assertEqual(r['tool_call']['status'], 'failed')
        self.assertEqual(r['tool_call']['reason'], 'It answered without calling the tool.')
        self.assertEqual(r['no_tool_needed']['status'], 'passed')

    def test_a_server_that_400s_on_tools_fails_and_quotes_it(self):
        r = rows(run(FakeServer(tools='reject')))['tool_call']
        self.assertEqual(r['status'], 'failed')
        self.assertIn('does not support tools', r['reason'])


class AModelThatShrugsOffAToolError(unittest.TestCase):
    def test_any_text_is_not_recovery(self):
        fake = FakeServer()

        def handler(request):
            if request.method == 'POST' and b'File not found' in request.content:
                body = {
                    'content': [{'type': 'text', 'text': 'Okay, done.'}],
                    'stop_reason': 'end_turn',
                }
                return httpx.Response(200, json=body)
            return fake(request)

        r = rows(run(handler))['tool_error']
        self.assertEqual(r['status'], 'failed')


class AMessagesOnlyServer(unittest.TestCase):
    def test_agents_run_on_the_messages_wire_too(self):
        # H1: pi speaks the Messages API on a Messages server, so agents pass there.
        report = run(FakeServer(chat=False))
        self.assertEqual(rows(report)['agent_path']['status'], 'passed')
        self.assertEqual(report['verdict'], checks.READY)
        self.assertEqual(report['wire'], 'messages')

    def test_a_server_with_no_route_for_pi_blocks(self):
        fake = FakeServer(chat=False)

        def handler(request):
            pi = request.method == 'POST' and 'bash' in str(
                json.loads(request.content).get('tools')
            )
            if pi:
                return httpx.Response(404, json={'error': 'no'})
            return fake(request)

        report = run(handler)
        r = rows(report)['agent_path']
        self.assertEqual(r['status'], 'unsupported')
        self.assertIn('agent_path', report['blocking'])


class ABufferingProxy(unittest.TestCase):
    def test_a_stream_that_arrives_all_at_once_is_not_timed(self):
        from unittest import mock

        from credentials_core.checks import fake_servers_harness

        with mock.patch.object(fake_servers_harness, 'PACE_S', 0):
            r = rows(run(FakeServer()))
        self.assertEqual(r['speed']['status'], 'inconclusive')
        self.assertIn("Couldn't measure speed", r['speed']['reason'])

    def test_shown_numbers_are_round(self):
        facts = rows(run(FakeServer()))['speed']
        self.assertNotRegex(facts['reason'] + facts['explain'], r'\d+\.\d{2,}')


class ASlowServer(unittest.TestCase):
    def test_timeouts_are_inconclusive_and_only_the_must_pass_checks_block(self):
        report = run(FakeServer(slow=True))
        r = rows(report)
        self.assertEqual(r['plain_reply']['status'], 'inconclusive')
        self.assertEqual(r['tool_call']['status'], 'inconclusive')
        # E3: "Calls a tool" and "Runs agents" must positively pass; the rest only warn.
        self.assertEqual(report['blocking'], ['tool_call', 'agent_path'])
        self.assertEqual(report['unconfirmed'], ['tool_call', 'agent_path'])
        self.assertEqual(report['verdict'], checks.NOT_READY)
        self.assertIn({'id': 'plain_reply', 'kind': 'unconfirmed'}, report['warnings'])

    def test_a_required_check_skipped_for_its_prerequisite_never_reads_ready(self):
        from credentials_core.checks import engine

        rows_ = [
            {
                'id': 'wire',
                'tier': 'required',
                'status': 'passed',
                'reason': '',
                'passed': None,
                'total': None,
            },
            {
                'id': 'window',
                'tier': 'required',
                'status': 'skipped',
                'reason': 'Needs streaming',
                'passed': None,
                'total': None,
            },
        ]
        self.assertEqual(engine.rollup(rows_)['blocking'], ['window'])


class AWrongKey(unittest.TestCase):
    def test_key_fails_with_todays_sentence_and_the_rest_need_a_connection(self):
        report = run(FakeServer(key=KEY), secret='not-the-key')
        r = rows(report)
        self.assertEqual(
            r['key_accepted']['reason'], serverprobe.SERVER_REJECTED_KEY.format(code=401)
        )
        self.assertEqual(r['reachable']['status'], 'passed')
        skipped = {i for i, x in r.items() if x['status'] == 'skipped'}
        self.assertEqual(len(skipped), 22)
        self.assertEqual(r['plain_reply']['reason'], 'Needs a working connection')
        self.assertEqual(report['blocking'], ['key_accepted'])
        self.assertFalse(report['legacy']['ok'])
        self.assertEqual(report['legacy']['error'], r['key_accepted']['reason'])

    def test_the_key_never_appears_in_any_row(self):
        report = run(FakeServer(key=KEY), secret='sk-wrong-key-that-is-long-enough-to-hide')
        self.assertNotIn('sk-wrong-key', repr(report['rows']))


class ASmallWindow(unittest.TestCase):
    def test_ollamas_default_4096_blocks_and_says_what_is_needed(self):
        report = run(FakeServer(window=4096))
        r = rows(report)['window']
        self.assertEqual(r['status'], 'failed')
        self.assertEqual(
            r['reason'],
            'Your server gives this model 4,096 tokens of room. Varic needs about 10,000 for its '
            'instructions, tools and an answer.',
        )
        self.assertIn('window', report['blocking'])

    def test_16k_passes(self):
        self.assertEqual(rows(run(FakeServer(window=16_384)))['window']['status'], 'passed')

    def test_a_server_that_does_not_say_is_inconclusive(self):
        self.assertEqual(rows(run(FakeServer(window=None)))['window']['status'], 'inconclusive')


class TheModelUnderTest(unittest.TestCase):
    def test_empty_field_tests_the_first_chat_model_not_an_embedder(self):
        fake = FakeServer(models=('nomic-embed', 'qwen3:8b'), embedders=('nomic-embed',))
        report = run(fake)
        self.assertEqual(report['model'], 'qwen3:8b')
        self.assertEqual(report['requested_model'], '')

    def test_a_named_model_is_the_one_tested(self):
        report = run(FakeServer(models=('a', 'b')), model='b')
        self.assertEqual(report['model'], 'b')

    def test_a_named_model_the_server_does_not_list_fails(self):
        report = run(FakeServer(), model='llama9')
        self.assertEqual(report['blocking'], ['model_available'])
        self.assertIn('does not list llama9', rows(report)['model_available']['reason'])

    def test_a_server_with_no_listing_and_no_name_asks_for_one(self):
        report = run(FakeServer(listing=False))
        self.assertTrue(report['needs_model'])
        self.assertTrue(report['legacy']['needs_model'])
        self.assertEqual(report['blocking'], ['model_available'])


class WhatTheDetailsShow(unittest.TestCase):
    def test_a_key_echoed_into_a_reply_is_hidden(self):
        report = run(FakeServer(key=KEY, echo_key=True), secret=KEY)
        shown = repr(report['rows'])
        self.assertNotIn(KEY, shown)
        self.assertIn('[hidden]', shown)

    def test_a_non_reply_body_is_described_never_shown(self):
        # HTML only on the chat route's real asks, so the wire check (one token) passes.
        fake = FakeServer(messages=False)

        def handler(request):
            if request.method == 'POST' and json.loads(request.content).get('max_tokens') != 1:
                return httpx.Response(200, html='<html><body>secret admin page</body></html>')
            return fake(request)

        report = run(handler)
        r = rows(report)['plain_reply']
        self.assertEqual(r['status'], 'failed')
        self.assertIn('Not a model reply', r['requests'][0]['got'])
        self.assertIn('text/html', r['requests'][0]['got'])
        self.assertNotIn('secret admin page', repr(report['rows']))

    def test_a_non_reply_body_fails_and_blocks_and_is_never_called_slow(self):
        report = run(FakeServer(messages=False, html=True))
        r = rows(report)['wire']
        # G8: an HTML page on the model route does not "speak a supported API".
        self.assertEqual(r['status'], 'failed')
        self.assertEqual(r['reason'], 'Your server answered, but not with a model reply.')
        self.assertIn('wire', report['blocking'])
        self.assertNotIn('unconfirmed', [w['kind'] for w in report['warnings']])

    def test_sent_shows_route_model_and_tool_names_only(self):
        sent = rows(run(FakeServer()))['tool_call']['requests'][0]['sent']
        self.assertTrue(sent.startswith('POST /v1/messages'))
        self.assertIn('"read_file"', sent)
        self.assertNotIn('input_schema', sent)
        self.assertNotIn('x-api-key', sent)

    def test_long_filler_is_shown_by_size(self):
        sent = rows(run(FakeServer()))['long_context']['requests'][0]['sent']
        self.assertIn('tokens more]', sent)
        self.assertLess(len(sent), 2100)


if __name__ == '__main__':
    unittest.main()
