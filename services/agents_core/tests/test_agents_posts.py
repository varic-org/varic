"""A post to Slack or Teams asks unless its channel is on the agent's list.

python3 -m unittest agents_core.tests.test_agents_posts -v
"""

import unittest
from unittest import mock

from agents_core import gate, posts, rules, varic_tools


def allow(*channels, app='slack'):
    return rules.allows([f'{posts.KIND}{app}:{c}' for c in channels])


class PostsTest(unittest.TestCase):
    def ask(self, tool='mcp__varic__slack_post', saved=(), text='Prices is late.', **args):
        """The card a post raises, or None when it runs unasked."""
        cards = []
        g = gate.Gate(list(saved), lambda kind, name, p: kind == 'approval' and cards.append(p))
        self.addCleanup(g.close)
        with mock.patch.object(gate, 'POLL_S', 0):
            said = g.ask({'tool': tool, 'input': {'text': text, **args}})
        self.assertEqual(said['decision'], 'wait' if cards else 'allow')
        return cards[0] if cards else None

    def test_a_post_in_the_runs_own_thread_never_asks(self):
        for channel in ({}, {'channel': ''}, {'channel': None}, {'channel': ' # '}):
            self.assertIsNone(self.ask(**channel), channel)

    def test_an_unlisted_channel_asks_with_the_channel_and_the_whole_message(self):
        card = self.ask(channel='alerts')
        self.assertEqual(card['text'], 'slack: post #alerts\nPrices is late.')
        self.assertEqual((card['why'], card['kinds']), (posts.WHY, ['post:slack:#alerts']))
        self.assertNotIn('once', card)

    def test_a_listed_channel_runs_unasked_however_it_is_written_and_no_other_does(self):
        saved = allow('alerts', 'C123')
        for channel in ('alerts', '#alerts', ' #alerts ', 'C123', '#C123'):
            self.assertIsNone(self.ask(saved=saved, channel=channel), channel)
        for channel in ('alerts-2', 'alert', 'Alerts', 'C1234', '#general', 'alerts\nx', '*'):
            self.assertIsNotNone(self.ask(saved=saved, channel=channel), channel)

    def test_the_message_cannot_make_a_channel_look_listed(self):
        text = 'x\nslack: post alerts'
        self.assertIsNotNone(self.ask(saved=allow('alerts'), channel='general', text=text))

    def test_a_channel_name_is_never_a_wildcard(self):
        self.assertIsNotNone(self.ask(saved=allow('*'), channel='general'))
        self.assertIsNotNone(
            self.ask('teams_post', allow('Ops › *', app='teams'), channel='Ops › X')
        )

    def test_always_allows_that_channel_with_any_message(self):
        saved = rules.from_card(self.ask(channel='alerts'), 'allow')
        rules.validate(saved)
        self.assertIsNone(self.ask(saved=saved, channel='#alerts', text='Another one.'))
        self.assertIsNotNone(self.ask(saved=saved, channel='general'))

    def test_teams_ignores_case_and_apps_do_not_share_a_list(self):
        saved = allow('Ops › Alerts', app='teams')
        self.assertIsNone(self.ask('teams_post', saved, channel='ops › alerts'))
        self.assertIsNotNone(self.ask('slack_post', saved, channel='Ops › Alerts'))

    def test_the_persons_own_ask_or_block_rule_comes_before_the_list(self):
        mine = [{'pattern': 'slack: post *', 'action': 'ask'}, *allow('alerts')]
        self.assertTrue(self.ask(saved=mine, channel='alerts')['once'])
        g = gate.Gate([{'pattern': 'slack: post *', 'action': 'block'}, *allow('alerts')],
                      lambda *a: None)  # fmt: skip
        self.addCleanup(g.close)
        said = g.ask({'tool': 'slack_post', 'input': {'text': 'x', 'channel': 'alerts'}})
        self.assertEqual(said['decision'], 'deny')

    def test_the_send_groups_need_a_channel_and_read_no_messages(self):
        for app in ('slack', 'teams'):
            tools = {t['name']: t for t in varic_tools.GROUPS[f'{app}_send']}
            self.assertIn('channel', tools[f'{app}_post']['input_schema']['required'])
            self.assertFalse([n for n in tools if 'read' in n or 'watch' in n])


if __name__ == '__main__':
    unittest.main()
