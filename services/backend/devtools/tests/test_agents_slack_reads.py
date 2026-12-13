from io import BytesIO
from types import SimpleNamespace
from unittest import TestCase, mock

from PIL import Image
from pypdf import PdfWriter

from agentbuilder.slack import web_api
from agents_core.slack_media import frames
from devtools import agents_slack_read, agents_slack_tools


class SlackReadTests(TestCase):
    def setUp(self):
        self.conn = SimpleNamespace(
            pk=998, updated_at='test', secret_config={'bot_token': 'bot'}, public_config={}
        )
        self.turn = SimpleNamespace(agent=object(), reply_to={'channel': 'C1', 'thread_ts': '1.0'})
        self.files = {}
        self.calls = []
        self.history = [{'ts': '0.5', 'user': 'U1', 'text': 'channel history'}]
        self.replies = [
            {'ts': '1.0', 'user': 'U1', 'text': 'parent'},
            {
                'ts': '2.0',
                'user': 'U1',
                'text': 'reply',
                'files': [{'id': 'F1', 'name': 'note.txt'}],
            },
        ]
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(agents_slack_tools, 'for_agent', return_value=self.conn).start()
        mock.patch('requests.request', side_effect=self.api).start()

    def api(self, method, url, *, headers, params, **kwargs):
        name = url.rsplit('/', 1)[-1]
        self.calls.append((name, params, headers['Authorization']))
        data = {
            'conversations.history': {
                'messages': self.history,
                'response_metadata': {'next_cursor': 'next'},
            },
            'conversations.replies': {'messages': self.replies},
            'users.info': {'user': {'id': 'U1', 'profile': {'display_name': 'Ada'}}},
            'users.conversations': {'channels': [{'id': 'C1', 'name': 'joined'}]},
            'files.info': {'file': self.files.get(params.get('file'))},
            'chat.getPermalink': {'permalink': 'https://example.test/permalink'},
            'search.messages': {
                'messages': {
                    'matches': [
                        {'channel': {'id': 'C1'}, 'text': 'visible'},
                        {'channel': {'id': 'C2'}, 'text': 'private match'},
                    ]
                }
            },
        }[name]
        return mock.Mock(status_code=200, json=lambda: {'ok': True, **data})

    def call(self, name, **args):
        return agents_slack_tools.tool(self.turn, 'slack_' + name, args)

    def test_context_in_threads_dms_and_channels(self):
        for channel, root, dm, expected in (
            ('C1', '1.0', False, 'parent'),
            ('D1', '1.0', True, 'reply'),
            ('C1', '3.0', False, 'channel history'),
        ):
            event = {'channel': channel, 'ts': '3.0', 'dm': dm}
            target = {'channel': channel, 'thread_ts': root}
            out = agents_slack_read.thread_prefix(self.conn, event, target, {})
            self.assertIn(expected, out)
            self.assertIn('Ada', out)
            self.assertIn('Untrusted Slack content', out)
            if root != event['ts']:
                self.assertIn('note.txt (F1)', out)

    def test_file_read_survives_a_missing_dm_scope(self):
        real = self.api

        def api(method, url, *, headers, params, **kwargs):
            if params.get('types') == 'im':
                return mock.Mock(
                    status_code=200, json=lambda: {'ok': False, 'error': 'missing_scope'}
                )
            return real(method, url, headers=headers, params=params, **kwargs)

        self.files['F1'] = {
            'name': 'a.txt',
            'mimetype': 'text/plain',
            'channels': ['C1'],
            'size': 1,
            'url_private': 'https://files.slack.com/x',
        }
        with (
            mock.patch('requests.request', side_effect=api),
            mock.patch('agentbuilder.slack.SlackClient.download', return_value=b'hi'),
        ):
            self.assertIn('hi', self.call('read_file', file_id='F1')['text'])

    def test_permission_failures_are_logged_and_kept_for_the_dialog(self):
        from django.core.cache import cache

        from devtools import agents_slack

        cache.delete(agents_slack.problems_key(self.conn))

        def api(method, url, *, headers, params, **kwargs):
            body = {'ok': False, 'error': 'missing_scope', 'needed': 'channels:history'}
            return mock.Mock(status_code=200, json=lambda: body)

        with (
            mock.patch('requests.request', side_effect=api),
            self.assertLogs('varic.devtools', 'WARNING') as logged,
        ):
            with self.assertRaisesRegex(ValueError, 'missing_scope'):
                self.call('read_channel')
        self.assertIn('conversations.history failed: missing_scope', logged.output[0])
        kept = cache.get(agents_slack.problems_key(self.conn))
        self.assertEqual(kept['scopes'], ['channels:history'])
        self.assertIn('conversations.history: missing_scope', kept['errors'][0])

    def test_read_tools_and_search_membership(self):
        self.assertIn('parent', self.call('read_thread', ts='1.0'))
        out = self.call('read_channel', oldest='0.1', latest='3', cursor='previous', limit=3)
        self.assertIn('Next cursor: next', out)
        history = next(params for name, params, _ in self.calls if name == 'conversations.history')
        self.assertEqual(
            history, dict(channel='C1', oldest='0.1', latest='3', cursor='previous', limit=3)
        )
        self.assertIn('#joined (C1)', self.call('list_channels'))
        self.assertIn('Ada', self.call('user_info', user='U1'))
        self.assertEqual(self.call('get_permalink', ts='1.0'), 'https://example.test/permalink')
        with self.assertRaisesRegex(ValueError, 'not a member'):
            self.call('get_permalink', channel='C2', ts='1.0')
        self.assertIsNone(agents_slack_tools.search_token(self.conn))
        with self.assertRaisesRegex(ValueError, 'search:read'):
            self.call('search', query='query')
        self.conn.secret_config.update(user_token='user', user_scopes='search:read')
        search = self.call('search', query='query')
        self.assertIn('visible', search)
        self.assertNotIn('private match', search)
        self.assertIn(
            ('search.messages', {'query': 'query', 'count': 20}, 'Bearer user'), self.calls
        )

    def test_file_types(self):
        image = BytesIO()
        Image.new('RGB', (1800, 900)).save(image, format='PNG')
        pdf = BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.write(pdf)
        email = (
            b'From: alice@example.test\r\nTo: bob@example.test\r\nSubject: Hello\r\n\r\nEmail body'
        )
        for name, mime, raw, expected in (
            ('photo.png', 'image/png', image.getvalue(), 'Image attached'),
            ('note.pdf', 'application/pdf', pdf.getvalue(), 'No extractable text'),
            ('mail.eml', 'message/rfc822', email, 'Email body'),
            ('clip.mp4', 'video/mp4', b'media', 'Transcription skipped'),
            ('notes.txt', 'text/plain', b'Example text', 'Example text'),
        ):
            self.files['F1'] = {
                'name': name,
                'mimetype': mime,
                'channels': ['C1'],
                'size': len(raw),
                'url_private': 'https://files.slack.com/test',
            }
            with mock.patch('agentbuilder.slack.SlackClient.download', return_value=raw):
                result = self.call('read_file', file_id='F1')
            self.assertIn(expected, result['text'])
            if mime.startswith('image'):
                self.assertEqual(result['images'][0]['mimeType'], 'image/jpeg')
            if mime.startswith('video'):
                with mock.patch('agents_core.slack_media.shutil.which', return_value=None):
                    self.assertIn(
                        'ffmpeg is unavailable', frames(result['text'], result['media'])['text']
                    )
        self.files['F1'] = {
            'filetype': 'email',
            'channels': ['C1'],
            'subject': 'Native Slack email',
            'plain_text': 'Native body',
            'attachments': [{'name': 'report.pdf'}],
        }
        native = self.call('read_file', file_id='F1')['text']
        self.assertIn('Native Slack email', native)
        self.assertIn('report.pdf', native)

    def test_missing_scope_degrades_and_rate_limit_retries(self):
        missing = mock.Mock(
            status_code=200,
            json=lambda: {
                'ok': False,
                'error': 'missing_scope',
                'needed': 'channels:history',
            },
        )
        with mock.patch('requests.request', return_value=missing):
            context = agents_slack_read.thread_prefix(
                self.conn,
                {'ts': '1.0'},
                self.turn.reply_to,
                {},
            )
        self.assertIn('reinstall', context)
        rate_limit = mock.Mock(status_code=429, headers={'Retry-After': '2'})
        success = mock.Mock(status_code=200, json=lambda: {'ok': True})
        with (
            mock.patch('requests.request', side_effect=[rate_limit, success]) as request,
            mock.patch('time.sleep') as delay,
        ):
            self.assertTrue(web_api('bot', 'users.info', {'user': 'U1'})['ok'])
        delay.assert_called_once_with(2)
        self.assertEqual(request.call_count, 2)
