"""An agent's sources tools at the gate (R777): the catalog's three plus `source_change`, its input
read once where the call enters, the subjects rules match, and a change that only a person can
allow, each time.

Run from services/:
    python -m unittest agents_core.tests.test_agents_sources -v
"""

import json
import threading
import time
import unittest

import httpx

from agents_core import gate, proxy, rules, varic_tools
from integrations.database import chat_tool as chat_db
from llm_core.sources import catalog

CHANGE = {'source': 'Sentry', 'tool': 'update_issue', 'args': {'id': 7, 'status': 'resolved'}}
NOT_OBJECT = 'args must be an object (a JSON object).'


class GroupTests(unittest.TestCase):
    def test_the_group_is_the_catalog_source_change_and_query_database(self):
        self.assertEqual(varic_tools.names(['sources']),
                         [*catalog.NAMES, 'source_change', chat_db.NAME])  # fmt: skip
        self.assertIs(varic_tools.GROUPS['sources'][-1], chat_db.SPEC)
        group = {t['name']: t for t in varic_tools.GROUPS['sources']}
        for spec in catalog.catalog_tools(None):
            self.assertEqual(group[spec['name']], spec)
        self.assertEqual(
            group['source_change']['input_schema'], group['source_call']['input_schema']
        )
        self.assertEqual(gate.EVERY_TIME, {'source_change': 'changes something in a source'})


class ReadInputTests(unittest.TestCase):
    def test_string_args_are_read_as_the_object_they_say(self):
        given = {**CHANGE, 'args': '{"status": "resolved", "id": 7}'}
        self.assertEqual(varic_tools.read_input('mcp__varic__source_change', given), (CHANGE, ''))

    def test_args_that_are_not_an_object_are_refused(self):
        for bad in ('not json', '[1]', 5):
            got = varic_tools.read_input('source_call', {**CHANGE, 'args': bad})
            self.assertEqual(got[1], NOT_OBJECT)

    def test_another_tool_or_absent_args_pass_untouched(self):
        self.assertEqual(varic_tools.read_input('Bash', {'command': 'ls'}), ({'command': 'ls'}, ''))
        self.assertEqual(varic_tools.read_input('sources', {}), ({}, ''))

    def test_another_tools_object_that_is_not_one_is_passed_as_sent(self):
        given = {'method': 'POST', 'path': '/x', 'body': [1, 2]}
        self.assertEqual(varic_tools.read_input('github', given), (given, ''))
        text = {'path': '/x', 'body': '{"a": 1}'}
        self.assertEqual(
            varic_tools.read_input('github', text), ({'path': '/x', 'body': {'a': 1}}, '')
        )

    def test_the_proxy_reads_it_before_the_gate_and_the_tool(self):
        seen, real = [], proxy.on_gate
        proxy.on_gate = lambda token, body: seen.append(body) or {'decision': 'allow'}
        self.addCleanup(setattr, proxy, 'on_gate', real)

        def ask(given):
            body = {'tool': 'source_call', 'input': given}
            return httpx.post(proxy.url('t', '127.0.0.1') + '/__gate', json=body).json()

        self.assertEqual(ask({**CHANGE, 'args': '[1]'}), {'decision': 'deny', 'reason': NOT_OBJECT})
        ask({**CHANGE, 'args': json.dumps(CHANGE['args'])})
        self.assertEqual(seen, [{'tool': 'source_call', 'input': CHANGE}])


class SubjectTests(unittest.TestCase):
    def test_a_read_and_a_change_have_their_own_subjects(self):
        read = {'source': 'Sentry', 'tool': 'search_issues', 'args': {'query': 'boom'}}
        self.assertEqual(rules.subject('mcp__varic__source_call', read)[1],
                         'source: Sentry search_issues {"query": "boom"}')  # fmt: skip
        self.assertEqual(rules.subject('source_change', CHANGE)[1],
                         'source change: Sentry update_issue {"id": 7, "status": "resolved"}')  # fmt: skip

    def test_a_change_is_never_cut(self):
        text = rules.subject('source_change', {**CHANGE, 'args': {'body': 'x' * 5000}})[1]
        self.assertIn('x' * 5000, text)

    def test_a_reads_arguments_are_redacted_and_cut(self):
        args = {'auth': 'ghp_' + 'a' * 30, 'body': 'x' * 900}
        text = rules.subject('source_call', {'source': 'S', 'tool': 't', 'args': args})[1]
        self.assertNotIn('ghp_', text)
        self.assertIn('[redacted]', text)
        self.assertTrue(text.endswith('more characters)'), text[-40:])

    def test_a_read_runs_straight_away_and_a_users_block_rule_holds(self):
        read = {'source': 'Sentry', 'tool': 'search_issues', 'args': {}}
        self.assertEqual(rules.decide([], 'source_call', read)[0], 'allow')
        mine = [{'pattern': 'source: Sentry *', 'action': 'block'}]
        self.assertEqual(rules.decide(mine, 'source_call', read)[0], 'block')
        other = {**read, 'source': 'Linear'}
        self.assertEqual(rules.decide(mine, 'source_call', other)[0], 'allow')

    def test_a_database_query_runs_straight_away_and_a_users_block_rule_holds(self):
        query = {'connection': 'app db', 'sql': 'select count(*) from users'}
        self.assertEqual(rules.subject('mcp__varic__query_database', query)[1],
                         'database: app db select count(*) from users')  # fmt: skip
        self.assertEqual(rules.decide([], 'query_database', query)[0], 'allow')
        mine = [{'pattern': 'database: app db *', 'action': 'block'}]
        self.assertEqual(rules.decide(mine, 'query_database', query)[0], 'block')
        self.assertNotIn('query_database', gate.EVERY_TIME)

    def test_padding_cannot_push_content_past_a_block_rule(self):
        read = {'source': 'Sentry', 'tool': 'get_event',
                'args': {'aaa': 'x' * 400, 'customer_email': '1'}}  # fmt: skip
        mine = [{'pattern': 'source: Sentry get_event *customer_email*', 'action': 'block'}]
        self.assertEqual(rules.decide(mine, 'source_call', read)[0], 'block')
        query = {'connection': 'prod', 'sql': ' ' * 400 + 'select salary from people'}
        mine = [{'pattern': 'database: prod *salary*', 'action': 'block'}]
        self.assertEqual(rules.decide(mine, 'query_database', query)[0], 'block')

    def test_a_block_on_a_source_blocks_its_changes(self):
        for pattern in ('source change: Sentry *', 'source: Sentry *'):
            blocked = [{'pattern': pattern, 'action': 'block'}]
            self.assertEqual(rules.decide(blocked, 'source_change', CHANGE)[0], 'block', pattern)


class ChangeCardTests(unittest.TestCase):
    def gate(self):
        g = gate.Gate([], None)
        self.addCleanup(g.close)
        self.steps, self.asked = [], []
        g.step = lambda kind, name, payload: self.steps.append((kind, payload))
        return g

    def ask(self, g, given=CHANGE):
        out = []
        threading.Thread(target=lambda: out.append(g.ask({'tool': 'source_change', 'input': given})),
                         daemon=True).start()  # fmt: skip
        while not out and not any(k == 'approval' for k, _ in self.steps):
            time.sleep(0.01)
        return out[0] if out else next(p for k, p in self.steps if k == 'approval')

    def test_the_card_asks_once_with_no_always(self):
        card = self.ask(self.gate())
        self.assertTrue(card['once'])
        self.assertEqual(card['why'], 'changes something in a source')
        self.assertTrue(card['text'].startswith('source change: Sentry update_issue'))
        self.assertEqual(rules.from_card(card, 'allow'), [])

    def test_an_allow_rule_does_not_answer_a_change(self):
        g = self.gate()
        g.rules = [{'pattern': 'source change: *', 'action': 'allow'}]
        self.assertIn('id', self.ask(g))

    def test_a_long_change_shows_whole_and_one_past_the_longest_is_refused(self):
        card = self.ask(self.gate(), {**CHANGE, 'args': {'body': 'x' * 5000}})
        self.assertIn('x' * 5000, card['full'])
        self.assertNotIn('more characters', card['full'])
        self.steps = []
        got = self.gate().ask(
            {'tool': 'source_change', 'input': {**CHANGE, 'args': {'b': 'x' * rules.LONGEST}}}
        )
        self.assertEqual(got['decision'], 'deny')
        self.assertIn('too long to show the person whole', got['reason'])

    def test_auto_approval_and_allow_all_never_answer_a_change(self):
        g = self.gate()
        g.auto = lambda tool, text: self.asked.append(text) or 0.99
        self.assertIn('id', self.ask(g))
        self.assertEqual(self.asked, [])
        g = self.gate()
        g.allow_all = True
        self.assertIn('id', self.ask(g))


if __name__ == '__main__':
    unittest.main()
