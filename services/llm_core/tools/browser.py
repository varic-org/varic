"""Model-facing schema for the turn-local Playwright browser."""

NAME = 'browser'
ACTIONS = (
    'open',
    'snapshot',
    'click',
    'type',
    'press',
    'wait_for_text',
    'screenshot',
    'console_errors',
)
TOOL = {
    'name': NAME,
    'description': (
        'Use the browser for this turn. Open an HTTP(S) URL with url, snapshot the page as '
        'accessibility text, click or type using a Playwright selector (type also takes text), '
        'press a key (optionally on a selector), wait_for_text with text, take a screenshot '
        'and get its workspace path, or read console_errors. Downloads are saved in the turn workspace.'
    ),
    'input_schema': {
        'type': 'object',
        'properties': {
            'action': {'type': 'string', 'enum': list(ACTIONS)},
            **{key: {'type': 'string'} for key in ('url', 'selector', 'text', 'key')},
        },
        'required': ['action'],
        'additionalProperties': False,
    },
}
