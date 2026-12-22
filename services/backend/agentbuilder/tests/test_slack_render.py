"""Slack adapter, what varic actually SAYS in the channel: broadcast tokens defused and
markdown rendered as Slack mrkdwn.

Hermetic: `sanitize_outbound` and `to_mrkdwn` are pure."""

from django.test import SimpleTestCase

from ..slack import sanitize_outbound, to_mrkdwn


class SanitizeTests(SimpleTestCase):
    def test_broadcast_tokens_defused(self):
        out = sanitize_outbound('hey <!channel> & <script>')
        self.assertNotIn('<!channel>', out)
        self.assertIn('&lt;!channel&gt;', out)
        self.assertIn('&amp;', out)


class ToMrkdwnTests(SimpleTestCase):
    def test_bold(self):
        self.assertEqual(to_mrkdwn('this is **bold** ok'), 'this is *bold* ok')
        self.assertEqual(to_mrkdwn('__also bold__'), '*also bold*')

    def test_lists_become_slack_bullets_and_numbers_stay(self):
        md = '- one\n* two\n  - nested\n+ three\n1. first\n2. second'
        self.assertEqual(to_mrkdwn(md), '• one\n• two\n    ◦ nested\n• three\n1. first\n2. second')

    def test_italic_and_strike_use_slack_marks(self):
        self.assertEqual(to_mrkdwn('*note* and **big**'), '_note_ and *big*')
        self.assertEqual(to_mrkdwn('~~gone~~'), '~gone~')
        self.assertEqual(to_mrkdwn('2 * 3 * 4'), '2 * 3 * 4')

    def test_code_blocks_keep_their_bullets_and_stars(self):
        out = to_mrkdwn('```python\n- x = a*b*c\n```')
        self.assertEqual(out, '```\n- x = a*b*c\n```')

    def test_headers_become_bold(self):
        self.assertEqual(to_mrkdwn('## Section'), '*Section*')
        self.assertEqual(to_mrkdwn('# Title\nbody'), '*Title*\nbody')

    def test_markdown_link_becomes_slack_link(self):
        self.assertEqual(to_mrkdwn('see [Google](https://g.com)'), 'see <https://g.com|Google>')

    def test_broadcast_token_defused(self):
        out = to_mrkdwn('hey <!channel> ship it')
        self.assertNotIn('<!channel>', out)
        self.assertIn('&lt;!channel&gt;', out)

    def test_horizontal_rule_stripped(self):
        self.assertNotIn('---', to_mrkdwn('a\n---\nb'))

    def test_plain_text_untouched(self):
        self.assertEqual(to_mrkdwn('just a normal sentence.'), 'just a normal sentence.')

    def test_pr_link_survives(self):
        # the launch_run PR-link body is a bare URL — must not be mangled
        out = to_mrkdwn('Done — I opened a PR: https://github.com/o/r/pull/5')
        self.assertIn('https://github.com/o/r/pull/5', out)


class ToMrkdwnForAgentsTests(SimpleTestCase):
    def test_mentions_and_channel_links_stay_when_asked_and_broadcasts_do_not(self):
        text = 'ping <@U1> in <#C1|ops> or <#C2>, not <!here>'
        self.assertEqual(
            to_mrkdwn(text, mentions=True), 'ping <@U1> in <#C1|ops> or <#C2>, not &lt;!here&gt;'
        )
        self.assertIn('&lt;@U1&gt;', to_mrkdwn('<@U1>'))

    def test_slack_links_and_group_mentions_stay_when_asked(self):
        text = 'see <https://x.io/a?b=1&c=2|the doc>, <mailto:a@b.co> and <!subteam^S1|@oncall>'
        self.assertEqual(to_mrkdwn(text, mentions=True), text)
        self.assertEqual(to_mrkdwn('<!channel> <!everyone|x>', mentions=True),
                         '&lt;!channel&gt; &lt;!everyone|x&gt;')  # fmt: skip

    def test_a_bare_broadcast_word_is_defused(self):
        out = to_mrkdwn('@here and @channel and @everyone, mail me@here.com', mentions=True)
        self.assertEqual(out, '@​here and @​channel and @​everyone, mail me@here.com')

    def test_code_is_left_alone_but_escaped(self):
        out = to_mrkdwn('**a** `x <y> **z**`\n```py\nif a<b: **k**\n```', mentions=True)
        self.assertEqual(out, '*a* `x &lt;y&gt; **z**`\n```\nif a&lt;b: **k**\n```')
