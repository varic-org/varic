"""Data in a Slack reply is a file, never pasted rows: a ```csv/```tsv block and a table of more
than 15 rows are uploaded into the thread, and a workspace that cannot take the upload gets the
data as a code block and a named missing permission.

DB-GATED: the reply tests are Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_slack_out
"""

import json
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase

from devtools import agents, agents_slack, agents_slack_reply
from devtools.agents_slack_out import pieces, split
from devtools.models import AgentTurn
from devtools.tests.test_cloud_agents_slack import SlackCase


def table(n):
    return '| day | prs |\n|---|---|\n' + '\n'.join(f'| d{i} | {i} |' for i in range(n))


class SplitTests(SimpleTestCase):
    def test_a_csv_block_is_a_file_named_by_the_label_before_it(self):
        text, files = split(
            'Answer first.\n\n**PRs merged, this week**\n```csv\na,b\n1,2\n```\nEnd.'
        )
        self.assertEqual(text, 'Answer first.\n\n**PRs merged, this week**\nEnd.')
        self.assertEqual(files, [('prs-merged-this-week.csv', 'a,b\n1,2\n')])

    def test_an_empty_csv_block_is_dropped_not_uploaded(self):
        self.assertEqual(split('Nothing found.\n```csv\n\n```'), ('Nothing found.', []))

    def test_a_label_names_only_the_file_right_under_it(self):
        _, files = split(f'**Per day**\n{table(16)}\nAnd the tickets:\n```csv\na\n```')
        self.assertEqual([n for n, _ in files], ['per-day.csv', 'a.csv'])

    def test_a_table_over_15_rows_is_a_csv_file_and_a_small_one_stays(self):
        text, files = split(f'## Per day\n{table(16)}\nSmall:\n{table(2)}')
        self.assertEqual(text, f'## Per day\nSmall:\n{table(2)}')
        [(name, data)] = files
        self.assertEqual(name, 'per-day.csv')
        self.assertEqual(data.splitlines()[:2], ['day,prs', 'd0,0'])
        self.assertEqual(len(data.splitlines()), 17)

    def test_unlabelled_files_are_named_by_their_columns_unique_and_tsv_keeps_its_kind(self):
        _, files = split('```csv\na,b\n```\n```CSV\na,b\n```\n```tsv\nc\td\n```\n```csv\n,\n```')
        self.assertEqual([n for n, _ in files], ['a-b.csv', 'a-b-2.csv', 'c-d.tsv', 'data.csv'])

    def test_a_label_that_is_a_file_name_does_not_double_the_extension(self):
        _, files = split('**november-2026-days.csv**\n```csv\nd\n1\n```')
        self.assertEqual(files[0][0], 'november-2026-days.csv')

    def test_pieces_keep_each_file_where_its_data_was(self):
        got = pieces('Intro.\n**Primes**\n```csv\np\n2\n```\nA closing note.')
        self.assertEqual(got, ['Intro.\n**Primes**', ('primes.csv', 'p\n2\n'), 'A closing note.'])

    def test_a_table_in_another_fence_is_left_alone(self):
        body = f'```\n{table(20)}\n```'
        self.assertEqual(split(body), (body, []))


class UploadReplyTests(SlackCase):
    def setUp(self):
        super().setUp()
        self.slack.post_message.side_effect = lambda ch, text, thread_ts=None, **kw: (
            self.posts.append((ch, text, thread_ts))
        )
        self.calls = []

    def reply(self, final, answer=None):
        self.trigger('mention')
        self.mention(ts='1.0')
        turn = AgentTurn.objects.get()
        agents.settle(turn, AgentTurn.Status.DONE, final=final)
        turn.refresh_from_db()

        def fake(verb, url, **kw):
            method = url.rsplit('/', 1)[-1]
            self.calls.append((verb, method, kw.get('params') or kw.get('json') or kw.get('data')))
            said = (answer or {}).get(method) or {'ok': True}
            if method == 'files.getUploadURLExternal' and said.get('ok'):
                said = {'ok': True, 'upload_url': 'https://files.slack.com/up/1', 'file_id': 'F1'}
            return mock.Mock(status_code=200, json=lambda: said)

        with (
            mock.patch('requests.request', side_effect=fake),
            mock.patch('requests.post', return_value=mock.Mock(status_code=200)) as up,
        ):
            agents_slack_reply.reply(turn)
        return up

    def test_a_csv_block_is_uploaded_into_the_thread_and_not_pasted(self):
        up = self.reply('Here are the PRs.\n```csv\nnumber,title\n1,Fix\n```')
        self.assertEqual(self.posts, [('C9', 'Here are the PRs.', '1.0')])
        files = [c for c in self.calls if c[1].startswith('files.')]
        self.assertEqual(files[0], ('POST', 'files.getUploadURLExternal',
                                    {'filename': 'number-title.csv', 'length': 19}))  # fmt: skip
        up.assert_called_once_with('https://files.slack.com/up/1', data=b'number,title\n1,Fix\n',
                                   timeout=30)  # fmt: skip
        verb, method, params = files[1]
        self.assertEqual((verb, method), ('POST', 'files.completeUploadExternal'))
        self.assertEqual((params['channel_id'], params['thread_ts']), ('C9', '1.0'))
        self.assertEqual(json.loads(params['files']), [{'id': 'F1', 'title': 'number-title.csv'}])

    def test_without_files_write_the_data_is_a_code_block_and_the_scope_is_named(self):
        no = {'ok': False, 'error': 'missing_scope', 'needed': 'files:write'}
        up = self.reply('Here.\n```csv\na,b\n```', {'files.getUploadURLExternal': no})
        up.assert_not_called()
        self.assertEqual(self.posts, [('C9', 'Here.', '1.0'), ('C9', '```\na,b\n```', '1.0')])
        seen = cache.get(agents_slack.problems_key(self.conn))
        self.assertIn('files:write', seen['scopes'])
        self.assertTrue(any('files.getUploadURLExternal' in e for e in seen['errors']))

    def test_a_refused_file_shows_only_its_first_rows(self):
        no = {'ok': False, 'error': 'missing_scope', 'needed': 'files:write'}
        rows = '\n'.join(f'{i},x' for i in range(300))
        self.reply(f'Here.\n```csv\n{rows}\n```', {'files.getUploadURLExternal': no})
        self.assertEqual(len(self.posts), 2)
        shown = self.posts[1][1]
        self.assertIn('39,x', shown)
        self.assertNotIn('40,x', shown)
        self.assertIn('First 40 of 300 rows', shown)

    def test_a_file_is_posted_between_the_text_before_and_after_it(self):
        order = []
        self.slack.post_message.side_effect = lambda ch, text, thread_ts=None, **kw: order.append(
            text
        )
        real = mock.patch('requests.post', side_effect=lambda *a, **k: (
            order.append('<file>'), mock.Mock(status_code=200))[1])  # fmt: skip
        with real:
            self.trigger('mention')
            self.mention(ts='1.0')
            turn = AgentTurn.objects.get()
            agents.settle(turn, AgentTurn.Status.DONE, final='Intro.\n```csv\np\n2\n```\nNote.')
            turn.refresh_from_db()
            ok = {'ok': True, 'upload_url': 'https://files.slack.com/up/1', 'file_id': 'F1'}
            with mock.patch(
                'requests.request', return_value=mock.Mock(status_code=200, json=lambda: ok)
            ):
                agents_slack_reply.reply(turn)
        self.assertEqual(order, ['Intro.', '<file>', 'Note.'])
