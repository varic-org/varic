"""What another app's Slack post says, read from its text, blocks and attachments. Run:
infra/scripts/backend_tests.sh devtools.tests.test_agents_slack_blocks"""

from django.test import SimpleTestCase

from devtools import agents_slack
from devtools.agents_slack_blocks import CUT, MOST, text_of
from devtools.tests import slack_app_posts as posts


def read(message):
    return agents_slack.plain(text_of(message))


def blocks(*found):
    return read({'blocks': list(found)})


class AlertTests(SimpleTestCase):
    def test_sentry_says_its_error_once_with_the_issue_link(self):
        url = 'https://acme.sentry.io/issues/5512340987/?project=42&referrer=slack'
        self.assertEqual(
            read(posts.SENTRY),
            '[backend] TypeError: cart is undefined (' + url + ')\n'
            ':red_circle: *TypeError: cart is undefined* (' + url + ')\n'
            "```\nCannot read properties of undefined (reading 'items')\n```\n"
            'State: *New*   First Seen: *just now*\n'
            'Project: backend (https://acme.sentry.io/projects/backend/)    Alert: High priority'
            '    Short ID: BACKEND-1K')  # fmt: skip

    def test_pagerduty_drops_the_text_its_blocks_repeat(self):
        said = read(posts.PAGERDUTY)
        self.assertEqual(said.count('Checkout latency high'), 1)
        self.assertIn('(https://acme.pagerduty.com/incidents/Q1)', said)
        self.assertIn('*Service:* checkout-api (https://acme.pagerduty.com/services/P1)', said)
        self.assertNotIn('no preview', said)
        self.assertNotIn('Acknowledge', said)

    def test_datadog_is_its_attachment_without_the_fallback(self):
        self.assertEqual(
            read(posts.DATADOG),
            'Triggered: [P1] Error rate is high on checkout-api '
            '(https://app.datadoghq.com/monitors/123?group=env%3Aprod)\n'
            'More than 5% of requests failed.\n\n`sum(last_5m):sum:errors{env:prod} > 5`\n\n'
            '@slack-alerts\nTags: env:prod, service:checkout-api')  # fmt: skip

    def test_grafana_github_cloudwatch_and_a_bare_webhook(self):
        grafana = read(posts.GRAFANA)
        self.assertEqual(grafana.count('[FIRING:1]'), 1)
        self.assertIn('Source: https://grafana.acme.io/alerting/grafana/abc/view', grafana)
        github = read(posts.GITHUB)
        self.assertIn('CI (https://github.com/acme/shop/actions/runs/991) failed in', github)
        self.assertIn('#128 Retry the payment call (https://github.com/acme/shop/pull/128)', github)
        self.assertIn('Branch: `main`\nStarted: Oct 9 at 08:53\nView logs (https://', github)
        aws = read(posts.CLOUDWATCH)
        self.assertIn('CloudWatch Alarm | checkout-5xx', aws)
        self.assertIn('Threshold Crossed', aws)
        self.assertIn('Metric | Value\nHTTPCode_5XX | 42', aws)
        self.assertIn('#alarmsV2:alarm/checkout-5xx)', aws)
        self.assertEqual(read(posts.WEBHOOK), 'Nightly backup failed: disk full & read-only')


class ShapeTests(SimpleTestCase):
    def test_rich_text_lists_links_quotes_and_mentions(self):
        section = lambda *e: {'type': 'rich_text_section', 'elements': list(e)}
        said = blocks({'type': 'rich_text', 'elements': [
            section({'type': 'user', 'user_id': 'U1'}, {'type': 'text', 'text': ' see '},
                    {'type': 'link', 'url': 'https://x.io/a', 'text': 'the run'},
                    {'type': 'emoji', 'name': 'fire'}),
            {'type': 'rich_text_list', 'style': 'ordered', 'elements': [
                section({'type': 'text', 'text': 'one'}), section({'type': 'text', 'text': 'two'})]},
            {'type': 'rich_text_list', 'style': 'bullet', 'indent': 1, 'elements': [
                section({'type': 'text', 'text': 'deep'})]},
            {'type': 'rich_text_quote', 'elements': [{'type': 'text', 'text': 'said\nso'}]},
        ]})  # fmt: skip
        self.assertEqual(said, '<@U1> see the run (https://x.io/a):fire:\n1. one\n2. two\n'
                               '  - deep\n> said\n> so')  # fmt: skip

    def test_a_mention_typed_as_plain_text_is_no_mention_in_what_is_stored(self):
        for block in ({'type': 'header', 'text': {'type': 'plain_text', 'text': '<@UBOT> go'}},
                      {'type': 'rich_text', 'elements': [{'type': 'rich_text_section', 'elements': [
                          {'type': 'text', 'text': '<@UBOT> go'}]}]}):  # fmt: skip
            self.assertNotIn('<@UBOT>', text_of({'blocks': [block]}))

    def test_a_fallback_counts_only_when_nothing_else_does(self):
        self.assertEqual(read({'attachments': [{'fallback': 'down'}]}), 'down')
        self.assertEqual(read({'attachments': [{'fallback': 'down', 'text': 'up'}]}), 'up')

    def test_a_line_whose_link_is_nowhere_else_is_kept(self):
        said = read({'text': '<https://x.io/1|Disk is full now>',
                     'blocks': [{'type': 'section', 'text': {'type': 'mrkdwn', 'text': 'Disk is full now'}}]})  # fmt: skip
        self.assertEqual(said, 'Disk is full now (https://x.io/1)\nDisk is full now')

    def test_an_unknown_or_broken_shape_never_raises(self):
        junk = [None, 7, 'x', [], {}, [None], [[1]], {'type': 3}, {'text': {'text': {'text': 1}}}]
        keys = ('text', 'fields', 'elements', 'rows', 'accessory', 'title', 'title_url', 'alt_text')
        kinds = ('section', 'header', 'context', 'actions', 'rich_text', 'table', 'image', 'new')
        for j in junk:
            text_of({'text': j, 'blocks': j, 'attachments': j})
            text_of(
                {'blocks': [{'type': k, key: v} for k in kinds for key in keys for v in (j, [j])]}
            )
            text_of({'attachments': [{key: v} for key in (*keys, 'blocks', 'actions', 'pretext', 'title_link',
                                                          'author_name', 'fallback') for v in (j, [j])]})  # fmt: skip
            for kind in ('rich_text_list', 'rich_text_section', 'link', 'user', 'new'):
                inside = [{'type': kind, 'elements': v, 'url': j, 'user_id': j, 'indent': j}
                          for v in (j, [j], [{'type': 'link', 'url': j, 'text': j}])]  # fmt: skip
                text_of({'blocks': [{'type': 'rich_text', 'elements': inside}]})

    def test_the_text_is_bounded(self):
        many = [{'type': 'section', 'text': {'type': 'mrkdwn', 'text': f'{i} ' + 'word ' * 600}}
                for i in range(100)]  # fmt: skip
        said = text_of(
            {'text': 'y ' * 40_000, 'blocks': many, 'attachments': [{'blocks': many}] * 100}
        )
        self.assertLessEqual(len(said), MOST + len(CUT) + 1)
        self.assertTrue(said.endswith(CUT))
