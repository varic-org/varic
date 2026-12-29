"""A Teams-started run answers in its thread with no agent name: 👀 while it works, ✅ or ❌ when
it ends (a rate-limited reaction is dropped), small tables as a card, bigger data linked to
Varic, nothing from a quiet run, and one line when it waits on an approval.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_teams_reply
"""

import json
from unittest import mock

from devtools import agents, agents_teams_out, agents_teams_reply, teams_client
from devtools.chat_pieces import SILENT
from devtools.models import AgentTurn
from devtools.tests.test_teams_auth import TeamsCase, message

THREAD_PATH = 'messageid%3D1001/activities'
Status = AgentTurn.Status


class TeamsReplyTests(TeamsCase):
    def setUp(self):
        super().setUp()
        self.trigger()

    def run_to(self, status=Status.DONE, **how):
        self.deliver(message())
        turn = AgentTurn.objects.get()
        agents.settle(turn, status, **how)
        turn.refresh_from_db()
        self.calls.clear()
        return turn

    def texts(self):
        return [a.get('text') for _, a in self.posts()]

    def test_the_answer_goes_into_the_thread_with_no_agent_name(self):
        turn = self.run_to(final='## Logs\nAll **clear**.')
        agents_teams_reply.reply(turn)
        ((where, activity),) = self.posts()
        self.assertTrue(where.endswith(THREAD_PATH), where)
        self.assertEqual((activity['text'], activity['textFormat']),
                         ('**Logs**\nAll **clear**.', 'markdown'))  # fmt: skip
        self.assertNotIn(self.agent['name'], json.dumps(self.calls))

    def test_eyes_go_on_the_mention_and_turn_into_a_check_when_it_is_done(self):
        self.deliver(message())
        self.assertIn(
            ('PUT', teams_client.EYES), [(m, u.rsplit('/', 1)[1]) for m, u, _ in self.calls]
        )
        self.assertIn('typing', [j and j.get('type') for _, _, j in self.calls])
        turn = AgentTurn.objects.get()
        agents.settle(turn, Status.DONE, final='ok')
        turn.refresh_from_db()
        self.calls.clear()
        agents_teams_reply.reply(turn)
        reactions = [(m, u.rsplit('/', 1)[1]) for m, u, _ in self.calls if '/reactions/' in u]
        self.assertEqual(reactions, [('DELETE', teams_client.EYES), ('PUT', teams_client.DONE)])

    def test_a_failed_run_gets_a_cross_and_says_why(self):
        turn = self.run_to(Status.FAILED, error='no model')
        agents_teams_reply.reply(turn)
        self.assertIn(('PUT', teams_client.FAILED),
                      [(m, u.rsplit('/', 1)[1]) for m, u, _ in self.calls])  # fmt: skip
        self.assertEqual(self.texts(), ['I could not finish: no model'])

    def test_a_rate_limited_reaction_waits_once_then_is_dropped_without_a_word(self):
        self.status['/reactions/'] = 429
        turn = self.run_to(final='ok')
        with mock.patch('devtools.teams_client.time.sleep') as slept:
            agents_teams_reply.reply(turn)
        reactions = [m for m, u, _ in self.calls if '/reactions/' in u]
        self.assertEqual(reactions, ['DELETE', 'DELETE', 'PUT', 'PUT'])
        self.assertEqual(slept.call_count, 2)
        self.assertEqual(self.texts(), ['ok'])

    def test_a_small_table_is_a_card_and_big_data_links_to_varic(self):
        rows = '\n'.join(f'| d{i} | {i} |' for i in range(20))
        small = '| day | n |\n|---|---|\n| mon | 3 |\n| tue | 0 |'
        turn = self.run_to(final=f'Counts:\n{small}\n\nAll:\n| day | n |\n|---|---|\n{rows}')
        agents_teams_reply.reply(turn)
        sent = [a for _, a in self.posts()]
        card = sent[1]['attachments'][0]
        self.assertEqual(card['contentType'], agents_teams_out.CARD)
        table = card['content']['body'][0]
        self.assertEqual((card['content']['version'], table['type']), ('1.5', 'Table'))
        cells = [[c['items'][0]['text'] for c in r['cells']] for r in table['rows']]
        self.assertEqual(cells, [['day', 'n'], ['mon', '3'], ['tue', '0']])
        big = sent[-1]['text']
        self.assertTrue(big.startswith('```\nday,n\nd0,0'), big)
        self.assertIn('[Full data in Varic](http', big)

    def test_an_answer_tags_people_in_its_text_and_its_table(self):
        self.answers = {'pagedmembers': {'members': [{'aadObjectId': 'a1', 'name': 'Ana'}]},
                        **self.answers}  # fmt: skip
        turn = self.run_to(final='Hi <@a1> and <@zz>\n\n| who |\n|---|\n| <@a1> |\n\nDone')
        agents_teams_reply.reply(turn)
        text, table, last = [a for _, a in self.posts()]
        tag = {'type': 'mention', 'text': '<at>Ana</at>', 'mentioned': {'id': 'a1', 'name': 'Ana'}}
        self.assertEqual(text['text'].strip(), 'Hi <at>Ana</at> and someone')
        self.assertEqual(text['entities'], [tag])
        self.assertEqual(table['attachments'][0]['content']['msteams'], {'entities': [tag]})
        self.assertNotIn('entities', last)

    def test_an_answer_is_still_posted_when_the_people_cannot_be_read(self):
        self.status = {'pagedmembers': 500, **self.status}
        agents_teams_reply.reply(self.run_to(final='Hi <@a1>'))
        self.assertEqual(self.texts(), ['Hi someone'])

    def test_a_quiet_run_posts_nothing(self):
        turn = self.run_to(final='done it')
        turn.settings = {**turn.settings, 'quiet': True}
        agents_teams_reply.reply(turn)
        self.assertEqual(self.calls, [])

    def test_no_answer_to_a_mention_says_so(self):
        turn = self.run_to(final='NOTHING')
        agents_teams_reply.reply(turn)
        self.assertEqual(self.texts(), [SILENT])

    def test_a_wait_on_an_approval_is_one_line_with_a_link_and_no_agent_name(self):
        turn = self.run_to(final='x')
        agents_teams_reply.waiting(turn, {'text': 'rm -rf build'})
        (text,) = self.texts()
        self.assertTrue(text.startswith('Waiting for your OK ([answer it in Varic](http'), text)
        self.assertTrue(text.endswith('to run `rm -rf build`'), text)
        self.assertNotIn(self.agent['name'], text)

    def test_a_long_answer_is_cut_into_messages_that_keep_code_blocks_whole(self):
        text = '```\n' + '\n'.join('x' * 50 for _ in range(30)) + '\n```'
        got = agents_teams_out.parts(text, limit=400)
        self.assertGreater(len(got), 1)
        self.assertTrue(all(p.count('```') % 2 == 0 and len(p) <= 400 for p in got))


class TeamsSecretTests(TeamsCase):
    def test_an_expired_secret_shows_reconnect_on_the_first_failure(self):
        self.trigger()
        self.deliver(message())
        turn = AgentTurn.objects.get()
        agents.settle(turn, Status.DONE, final='ok')
        refused = teams_client.TeamsError('AADSTS7000222: expired', code='7000222', status=401)
        with mock.patch('devtools.teams_client.token', side_effect=refused):
            agents_teams_reply.reply(turn)
        r = self.client.get(f'/api/agents/teams/?workspace_id={self.project.workspace_id}')
        body = r.json()
        self.assertEqual((body['listening'], body['reason']),
                         (False, teams_client.BROKEN['7000222']))  # fmt: skip
