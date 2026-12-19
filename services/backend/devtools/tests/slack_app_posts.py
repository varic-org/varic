"""Posts as alert apps make them, in the shapes Slack's Events API delivers."""

SENTRY_URL = 'https://acme.sentry.io/issues/5512340987/?project=42&amp;referrer=slack'


def _app(name, app_id, bot_id, **more):
    return {'type': 'message', 'channel': 'C9', 'channel_type': 'channel', 'ts': '10.0',
            'team': 'T1', 'bot_id': bot_id, 'app_id': app_id, 'user': f'U{bot_id}', 'text': '',
            'bot_profile': {'id': bot_id, 'app_id': app_id, 'name': name, 'team_id': 'T1'},
            **more}  # fmt: skip


SENTRY = _app(
    'Sentry', 'A011MFBJEUU', 'BSENTRY',
    text=f'[backend] <{SENTRY_URL}|TypeError: cart is undefined>',
    blocks=[
        {'type': 'section', 'block_id': '{"issue":5512340987}',
         'text': {'type': 'mrkdwn', 'text': f':red_circle: <{SENTRY_URL}|*TypeError: cart is undefined*>'}},
        {'type': 'rich_text', 'elements': [{'type': 'rich_text_preformatted', 'border': 0, 'elements': [
            {'type': 'text', 'text': "Cannot read properties of undefined (reading 'items')"}]}]},
        {'type': 'context', 'elements': [
            {'type': 'mrkdwn', 'text': 'State: *New*   First Seen: *just now*'}]},
        {'type': 'actions', 'elements': [
            {'type': 'button', 'action_id': 'resolve', 'text': {'type': 'plain_text', 'text': 'Resolve'}, 'value': 'x'},
            {'type': 'static_select', 'placeholder': {'type': 'plain_text', 'text': 'Select Assignee...'}}]},
        {'type': 'context', 'elements': [{'type': 'mrkdwn', 'text':
            'Project: <https://acme.sentry.io/projects/backend/|backend>    Alert: High priority    Short ID: BACKEND-1K'}]},
    ],
)  # fmt: skip

PAGERDUTY = _app(
    'PagerDuty', 'A1FKYAUUX', 'BPD',
    text='Triggered #8812: Checkout latency high',
    attachments=[{'id': 1, 'color': 'EB4D4B', 'fallback': '[no preview available]', 'blocks': [
        {'type': 'section', 'text': {'type': 'mrkdwn', 'text':
            '*<https://acme.pagerduty.com/incidents/Q1|Triggered #8812: Checkout latency high>*'}},
        {'type': 'section', 'fields': [
            {'type': 'mrkdwn', 'text': '*Service:* <https://acme.pagerduty.com/services/P1|checkout-api>'},
            {'type': 'mrkdwn', 'text': '*Urgency:* High'}, {'type': 'mrkdwn', 'text': '*Assigned:* <@U77>'}]},
        {'type': 'actions', 'elements': [{'type': 'button', 'action_id': 'ack',
            'text': {'type': 'plain_text', 'text': 'Acknowledge'}}]},
    ]}],
)  # fmt: skip

DATADOG = _app(
    'Datadog', 'A0DATADOG', 'BDD',
    attachments=[{
        'id': 1, 'color': 'a30200', 'mrkdwn_in': ['text'],
        'title': 'Triggered: [P1] Error rate is high on checkout-api',
        'title_link': 'https://app.datadoghq.com/monitors/123?group=env%3Aprod',
        'text': 'More than 5% of requests failed.\n\n`sum(last_5m):sum:errors{env:prod} &gt; 5`\n\n@slack-alerts',
        'fields': [{'title': 'Tags', 'value': 'env:prod, service:checkout-api', 'short': False}],
        'fallback': 'Triggered: [P1] Error rate is high on checkout-api',
    }],
)  # fmt: skip

#: Alertmanager through an incoming webhook: no `user`, its own shown name.
GRAFANA = {
    'type': 'message', 'subtype': 'bot_message', 'channel': 'C9', 'channel_type': 'group',
    'ts': '10.0', 'text': '', 'username': 'Grafana', 'bot_id': 'BGRAF',
    'attachments': [{
        'fallback': '[FIRING:1] HighMemory (prod node-7)', 'color': 'D63232',
        'title': '[FIRING:1] HighMemory (prod node-7)',
        'title_link': 'https://grafana.acme.io/alerting/list',
        'text': '**Firing**\n\nValue: A=93.1\nLabels:\n - alertname = HighMemory\n - instance = node-7\n'
                'Source: <https://grafana.acme.io/alerting/grafana/abc/view>',
        'footer': 'Grafana v11.2.0', 'ts': 1760000000,
    }],
}  # fmt: skip

GITHUB = _app(
    'GitHub', 'A01BP7R4KNY', 'BGH',
    attachments=[{
        'fallback': '[acme/shop] Workflow run failed: CI', 'color': 'cb2431',
        'pretext': '<https://github.com/acme/shop/actions/runs/991|CI> failed in '
                   '<https://github.com/acme/shop|acme/shop>',
        'author_name': 'octocat', 'author_link': 'https://github.com/octocat',
        'title': '#128 Retry the payment call', 'title_link': 'https://github.com/acme/shop/pull/128',
        'fields': [{'title': 'Branch', 'value': '`main`', 'short': True},
                   {'title': 'Started', 'value': '<!date^1760000000^{date_short_pretty} at {time}|Oct 9 at 08:53>'}],
        'actions': [{'type': 'button', 'text': 'View logs', 'url': 'https://github.com/acme/shop/actions/runs/991/logs'}],
    }],
)  # fmt: skip

CLOUDWATCH = _app(
    'Amazon Q Developer', 'A6L22LZNH', 'BAWS',
    text=':rotating_light: *CloudWatch Alarm | checkout-5xx | us-east-1 | Account: 123456789012*',
    attachments=[{'fallback': '[no preview available]', 'color': 'd13212', 'blocks': [
        {'type': 'header', 'text': {'type': 'plain_text', 'text': 'checkout-5xx in ALARM', 'emoji': True}},
        {'type': 'markdown', 'text': 'Threshold Crossed: 1 datapoint [42.0] was greater than 10.0.'},
        {'type': 'table', 'rows': [
            [{'type': 'raw_text', 'text': 'Metric'}, {'type': 'raw_text', 'text': 'Value'}],
            [{'type': 'raw_text', 'text': 'HTTPCode_5XX'}, {'type': 'rich_text', 'elements': [
                {'type': 'rich_text_section', 'elements': [{'type': 'text', 'text': '42'}]}]}]]},
        {'type': 'section', 'text': {'type': 'mrkdwn', 'text':
            '<https://console.aws.amazon.com/cloudwatch/home?region=us-east-1#alarmsV2:alarm/checkout-5xx|Open in CloudWatch>'}},
    ]}],
)  # fmt: skip

WEBHOOK = {'type': 'message', 'subtype': 'bot_message', 'channel': 'C9', 'ts': '10.0',
           'bot_id': 'BHOOK', 'text': 'Nightly backup failed: disk full &amp; read-only'}  # fmt: skip

ALL = {'Sentry': SENTRY, 'PagerDuty': PAGERDUTY, 'Datadog': DATADOG, 'Grafana': GRAFANA,
       'GitHub': GITHUB, 'Amazon Q Developer': CLOUDWATCH, 'Another app': WEBHOOK}  # fmt: skip
