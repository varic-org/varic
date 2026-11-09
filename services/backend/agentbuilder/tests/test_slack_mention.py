"""Slack adapter, the mention -> workflow task: which channel may spend, what the
composed payload carries (ground truth first, bot lines out, image attachments
downloaded, the connected repo named), and the per-thread guard that stops a second
mention from launching a run while one is still active.

Hermetic: no real Slack. `process_slack_mention` patches SlackClient and the workflow
task, so nothing leaves the process."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from devtools.factories import workspace_for
from devtools.models import Project

from ..models import Connection, WorkflowRun


class ProcessMentionTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(
            workspace=workspace_for(self.user), name='p', owner=self.user
        )
        self.conn = Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='slack',
            name='ws',
            public_config={'team_id': 'T1', 'channels': ['C1']},
        )
        self.conn.secret_config = {'bot_token': 'xoxb-1'}
        self.conn.save()
        # No manual workflow — process_slack_mention auto-materializes the default
        # "varic in Slack" workflow for the project (that's the one that fires).

    def _event(self, channel='C1'):
        return {
            'team_id': 'T1',
            'channel': channel,
            'ts': '9',
            'user': 'U1',
            'text': '@varic fix the login bug',
            'event_id': 'Ev1',
        }

    def test_allowlisted_mention_fires_workflow(self):
        from ..tasks import process_slack_mention

        replies = [
            {'user': 'U1', 'text': 'the login is broken', 'ts': '8'},
            {'user': 'U1', 'text': '@varic fix it', 'ts': '9'},
        ]
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            C.return_value.replies.return_value = replies
            process_slack_mention(self._event())
        run.delay.assert_called_once()
        payload = run.delay.call_args[0][1]
        self.assertEqual(payload['via'], 'slack')
        # ground truth leads the composed text; bot lines excluded
        self.assertIn('the login is broken', payload['text'])
        self.assertTrue(payload['text'].startswith('REQUEST'))

    def _run(self, status, thread_ts='9'):
        return WorkflowRun.objects.create(
            owner=self.user,
            project=self.project,
            spec={'nodes': [], 'edges': []},
            status=status,
            trigger_payload={'via': 'slack', 'channel': 'C1', 'thread_ts': thread_ts},
        )

    def test_active_run_blocks_second_mention(self):
        from ..tasks import process_slack_mention

        self._run(WorkflowRun.Status.AWAITING_APPROVAL)
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            process_slack_mention(self._event())
        run.delay.assert_not_called()
        self.assertIn('waiting for your approval', C.return_value.post_message.call_args[0][1])

    def test_running_run_blocks_with_hangtight(self):
        from ..tasks import process_slack_mention

        self._run(WorkflowRun.Status.RUNNING)
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            process_slack_mention(self._event())
        run.delay.assert_not_called()
        self.assertIn('still working', C.return_value.post_message.call_args[0][1])

    def test_completed_run_does_not_block(self):
        from ..tasks import process_slack_mention

        self._run(WorkflowRun.Status.DONE)
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            C.return_value.replies.return_value = []
            process_slack_mention(self._event())
        run.delay.assert_called_once()

    def test_active_run_in_OTHER_thread_does_not_block(self):
        from ..tasks import process_slack_mention

        self._run(WorkflowRun.Status.RUNNING, thread_ts='other')
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            C.return_value.replies.return_value = []
            process_slack_mention(self._event())
        run.delay.assert_called_once()

    def test_image_attachments_download_into_payload(self):
        from ..tasks import process_slack_mention

        event = dict(
            self._event(),
            files=[
                {'mimetype': 'image/png', 'url_private': 'https://slack/f.png'},
                {
                    'mimetype': 'text/plain',
                    'url_private': 'https://slack/f.txt',
                },  # not an image → skipped
            ],
        )
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            C.return_value.replies.return_value = []
            C.return_value.download.return_value = b'PNGDATA'
            process_slack_mention(event)
        images = run.delay.call_args[0][1]['images']
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]['media_type'], 'image/png')
        self.assertTrue(images[0]['data'])

    def test_connected_repo_is_in_the_payload_text(self):
        from ..tasks import process_slack_mention

        self.project.github_repo = 'o/r'
        self.project.save()
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            C.return_value.replies.return_value = []
            process_slack_mention(self._event())
        payload = run.delay.call_args[0][1]
        self.assertEqual(payload['repo'], 'o/r')
        self.assertIn('CONNECTED REPO: o/r', payload['text'])

    def test_channel_not_in_allowlist_is_dropped(self):
        from ..tasks import process_slack_mention

        with (
            patch('agentbuilder.slack.SlackClient'),
            patch('agentbuilder.api_workflow._slack_dedup_seen', return_value=False),
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            process_slack_mention(self._event(channel='C-OTHER'))
        run.delay.assert_not_called()

    def test_empty_allowlist_denies_all(self):
        # deny-by-default: an unset/empty allowlist blocks every channel
        from ..tasks import process_slack_mention

        self.conn.public_config = {'team_id': 'T1'}
        self.conn.save()
        with (
            patch('agentbuilder.slack.SlackClient'),
            patch('agentbuilder.api_workflow._slack_dedup_seen', return_value=False),
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            process_slack_mention(self._event(channel='C1'))
        run.delay.assert_not_called()

    def test_star_allowlist_allows_any_channel(self):
        from ..tasks import process_slack_mention

        self.conn.public_config = {'team_id': 'T1', 'channels': ['*']}
        self.conn.save()
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            C.return_value.replies.return_value = []
            process_slack_mention(self._event(channel='C-ANY'))
        run.delay.assert_called_once()


class DeniedMentionSaysSoTests(TestCase):
    """A mention we MATCH to a project and then refuse must not be silence.

    A uat mention was dropped by the allowlist and nothing was said anywhere — the
    product looked dead when it was merely unconfigured. The deny
    rule itself is unchanged; only its silence is.

    ONCE PER THREAD, and the latch is the webhook's own redis dedup rather than a second
    mechanism. It is taken BEFORE the post for the reason `_reveal_details` states:
    at-most-once beats at-least-once when the cost of the extra one is a bot repeating
    itself in a channel it was just told to stay out of.
    """

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(
            workspace=workspace_for(self.user), name='p', owner=self.user
        )
        self.conn = Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='slack',
            name='ws',
            public_config={'team_id': 'T1', 'channels': ['C1']},
        )
        self.conn.secret_config = {'bot_token': 'xoxb-1'}
        self.conn.save()

    def _event(self, channel='C-OTHER', ts='9'):
        return {'team_id': 'T1', 'channel': channel, 'ts': ts, 'user': 'U1', 'text': '@varic hi'}

    def test_it_names_the_channel_and_where_to_fix_it(self):
        from ..tasks import process_slack_mention
        from ..tasks_slack import CHANNEL_NOT_ALLOWED

        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.api_workflow._slack_dedup_seen', return_value=False),
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            process_slack_mention(self._event())
        run.delay.assert_not_called()
        args, kwargs = C.return_value.post_message.call_args
        self.assertEqual(args[0], 'C-OTHER')
        self.assertIn('C-OTHER', args[1])  # the channel is NAMED, not "this channel"
        self.assertIn('Integrations', args[1])  # and so is the one place to fix it
        self.assertEqual(args[1], CHANNEL_NOT_ALLOWED.format(channel='C-OTHER'))
        self.assertEqual(kwargs['thread_ts'], '9')  # in the thread, never the channel top

    def test_a_repeat_mention_in_the_same_thread_is_not_told_twice(self):
        from ..tasks import process_slack_mention

        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.api_workflow._slack_dedup_seen', side_effect=[False, True]),
            patch('agentbuilder.tasks.run_workflow_task'),
        ):
            process_slack_mention(self._event())
            process_slack_mention(self._event())
        C.return_value.post_message.assert_called_once()

    def test_a_mention_that_matches_no_connection_stays_silent(self):
        """An unknown workspace is not ours to answer in — a different case from a
        channel we were configured out of, and it must stay quiet."""
        from ..tasks import process_slack_mention

        # A second workspace, so the single-connection dogfood fallback cannot fire and
        # the unknown team really does resolve to nothing.
        stranger = get_user_model().objects.create_user(username='x', password='pw')
        other = Project.objects.create(workspace=workspace_for(stranger), name='p2', owner=stranger)
        Connection.objects.create(
            workspace=other.workspace,
            owner=self.user,
            integration='slack',
            name='ws2',
            public_config={'team_id': 'T2', 'channels': ['C9']},
        )
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.api_workflow._slack_dedup_seen', return_value=False),
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            out = process_slack_mention(dict(self._event(), team_id='T-UNKNOWN'))
        self.assertEqual(out, 'no connection')
        run.delay.assert_not_called()
        C.assert_not_called()

    def test_a_slack_error_on_the_notice_is_not_an_exception(self):
        from ..slack import SlackError
        from ..tasks import process_slack_mention

        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.api_workflow._slack_dedup_seen', return_value=False),
            patch('agentbuilder.tasks.run_workflow_task'),
        ):
            C.return_value.post_message.side_effect = SlackError('not_in_channel')
            self.assertEqual(process_slack_mention(self._event()), 'channel not allowed')


class _FakeLatch:
    """An in-memory stand-in for the redis latch, so the notice's ONCE guarantee is driven
    through `process_slack_mention` rather than asserted about a mock's call count."""

    def __init__(self):
        self.keys = set()

    def seen(self, *keys, ttl=None, on_error=False):
        hit = any(k in self.keys for k in keys)
        self.keys.update(k for k in keys if k)
        return hit

    def clear(self, *keys):
        self.keys.difference_update(keys)


class TheNoticeIsSaidOnceTests(TestCase):
    """Once per CHANNEL, not once per key that happens to be minted.

    Three ways the guarantee was broken, each with its own probe: a redis outage made the
    latch untakeable (4 mentions, 4 notices), a failed post held the latch for a week
    (2 mentions, 1 attempt, then silence), and a top-level mention falls back to its own
    `ts` for `thread_ts` — so five people mentioning varic in one channel minted five
    keys and got five notices.
    """

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(
            workspace=workspace_for(self.user), name='p', owner=self.user
        )
        self.conn = Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='slack',
            name='ws',
            public_config={'team_id': 'T1', 'channels': ['C1']},
        )
        self.conn.secret_config = {'bot_token': 'xoxb-1'}
        self.conn.save()
        self.latch = _FakeLatch()

    def _event(self, ts='9', thread_ts=None, channel='C-OTHER'):
        e = {'team_id': 'T1', 'channel': channel, 'ts': ts, 'user': 'U1', 'text': '@varic hi'}
        if thread_ts:
            e['thread_ts'] = thread_ts
        return e

    def _mentions(self, events, post_side_effect=None):
        from ..tasks import process_slack_mention

        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.api_workflow._slack_dedup_seen', self.latch.seen),
            patch('agentbuilder.api_workflow._slack_dedup_clear', self.latch.clear),
            patch('agentbuilder.tasks.run_workflow_task'),
        ):
            if post_side_effect:
                C.return_value.post_message.side_effect = post_side_effect
            for e in events:
                process_slack_mention(e)
            return C.return_value.post_message

    def test_four_mentions_in_one_thread_are_told_once(self):
        post = self._mentions([self._event(thread_ts='1') for _ in range(4)])
        post.assert_called_once()

    def test_five_TOP_LEVEL_mentions_in_one_channel_are_told_once(self):
        """Each one is its own thread root, so the per-thread key is unique every time. A
        coarser per-CHANNEL latch is what makes the promise hold for real people."""
        post = self._mentions([self._event(ts=str(n)) for n in range(5)])
        post.assert_called_once()

    def test_a_different_channel_is_still_told(self):
        """The channel latch must not become a gag: being refused in #a says nothing about
        whether anyone has been told about #b."""
        post = self._mentions([self._event(channel='C-A'), self._event(channel='C-B')])
        self.assertEqual(post.call_count, 2)

    def test_a_post_that_failed_releases_its_latch(self):
        from ..slack import SlackError

        self._mentions([self._event(thread_ts='1')], post_side_effect=SlackError('ratelimited'))
        self.assertFalse(self.latch.keys)  # NOT held for a week on one transient failure

    def test_a_post_that_failed_is_retried_by_the_next_mention(self):
        from ..slack import SlackError

        post = self._mentions(
            [self._event(thread_ts='1'), self._event(thread_ts='1')],
            post_side_effect=[SlackError('ratelimited'), None],
        )
        self.assertEqual(post.call_count, 2)  # the retry got through
        self.assertEqual(self.latch.keys, {'deny:C-OTHER', 'deny:C-OTHER:1'})  # and now it holds

    def test_a_redis_outage_never_makes_it_repeat_itself(self):
        """Fail CLOSED here. With no latch to take, the old code posted on every mention —
        varic saying the same sentence four times in a channel it was told to stay out of."""
        from ..tasks import process_slack_mention

        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('redis.Redis.from_url', side_effect=OSError('redis is down')),
            patch('agentbuilder.tasks.run_workflow_task'),
        ):
            for _ in range(4):
                process_slack_mention(self._event(thread_ts='1'))
        C.return_value.post_message.assert_not_called()


class TheAnswerLaneSeesItsOwnEarlierRepliesTests(TestCase):
    """Two renderings of one thread, and which lane binds which.

    The bot-exclusion had a real reason — the bot's own diagnosis must never become the
    objective a coding run is built from — and it was applied to all five lanes. So a
    follow-up ("@varic can you give technical details") reached the answerer with no answer to
    add detail to, and it re-derived the first reply from scratch."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(
            workspace=workspace_for(self.user), name='p', owner=self.user
        )
        conn = Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='slack',
            name='ws',
            public_config={'team_id': 'T1', 'channels': ['C1']},
        )
        conn.secret_config = {'bot_token': 'xoxb-1'}
        conn.save()

    def _payload(self):
        from ..tasks import process_slack_mention

        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            C.return_value.replies.return_value = [
                {'user': 'U1', 'text': 'checkout is broken', 'ts': '8'},
                {'bot_id': 'B1', 'text': 'About a quarter of checkouts fail.', 'ts': '9'},
                {'user': 'U1', 'text': '@varic can you give technical details', 'ts': '10'},
            ]
            process_slack_mention(
                {
                    'team_id': 'T1',
                    'channel': 'C1',
                    'ts': '10',
                    'user': 'U1',
                    'text': '@varic can you give technical details',
                    'event_id': 'Ev1',
                }
            )
        return run.delay.call_args[0][1]

    def test_the_summarizer_still_never_sees_the_bots_own_words(self):
        """The exclusion this fix must not weaken: an objective a coding run is built from
        may not be built out of varic's own last guess."""
        payload = self._payload()
        self.assertNotIn('About a quarter of checkouts fail', payload['text'])
        self.assertTrue(payload['text'].startswith('REQUEST'))

    def test_the_answer_lane_gets_the_prior_turn_and_knows_it_is_its_own(self):
        payload = self._payload()
        self.assertIn('About a quarter of checkouts fail', payload['text_with_replies'])
        self.assertIn('YOU (varic, earlier)', payload['text_with_replies'])
        self.assertIn('checkout is broken', payload['text_with_replies'])

    def test_only_the_answer_lane_binds_it(self):
        """`classify` and `summarize` keep the bot-free text; a binding that drifted would
        undo the protection above without changing a line of `_compose_slack_text`."""
        from ..slack_seed import _SLACK_NODES

        cfg = {n['id']: n['config']['cfg'] for n in _SLACK_NODES}
        self.assertEqual(cfg['respond']['input'], '{{ start.text_with_replies }}')
        self.assertEqual(cfg['classify']['input'], '{{ start.text }}')
        self.assertEqual(cfg['summarize']['input'], '{{ start.text }}')

    def test_both_renderings_name_the_connected_repo(self):
        """The answerer that loses the prefix goes back to asking "which repo"."""
        self.project.github_repo = 'o/r'
        self.project.save()
        payload = self._payload()
        for key in ('text', 'text_with_replies'):
            self.assertTrue(payload[key].startswith('CONNECTED REPO: o/r'), key)
