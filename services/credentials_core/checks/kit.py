"""What the checks borrow from the product: its real tools, prompts and readers.

They live in the host (the chat tools and the classify prompts are Django-side), and this
package imports no host — so the host hands them in, the way a store is an argument to
`resolve()`. `devtools/endpoint_checks.kit()` builds the real one; `plain()` is a stand-in
with the same tool names and required arguments, for this package's own tests.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

#: Pi's first request on each wire, captured from pi itself (see each file's `captured` line).
PI_FIXTURES = {
    'chat-completions': Path(__file__).with_name('pi_1_0_2_request.json'),
    'messages': Path(__file__).with_name('pi_1_0_2_messages_request.json'),
}


@dataclass(frozen=True)
class Kit:
    #: The real chat tool definitions, Messages-shaped (`name`, `description`, `input_schema`).
    tools: tuple
    #: The smallest served window Varic's own first requests fit in (spec §2.2), in tokens.
    min_window: int
    #: True when a reply's whole text is a tool call written as words.
    prose_call: Callable
    #: `(instruction, data, options) -> (system, user)`, the workflow Classify prompts.
    classify: Callable
    #: `(text, options) -> option`, the workflow Classify reader.
    match_label: Callable
    #: Pi's captured request per wire: `{wire: {pi_version, path, request}}`.
    pi: dict


def pi_request():
    return {
        wire: json.loads(path.read_text(encoding='utf-8')) for wire, path in PI_FIXTURES.items()
    }


def _schema(props, required):
    return {
        'type': 'object',
        'properties': {p: {'type': 'string'} for p in props},
        'required': list(required),
    }


PLAIN_TOOLS = (
    {
        'name': 'read_file',
        'description': 'Read a file.',
        'input_schema': _schema(['path'], ['path']),
    },
    {
        'name': 'grep_code',
        'description': 'Search the code.',
        'input_schema': _schema(['pattern', 'extension', 'path'], ['pattern']),
    },
    {
        'name': 'query_database',
        'description': 'Run one read-only SQL query on a connected database.',
        'input_schema': _schema(['connection', 'sql'], ['connection', 'sql']),
    },
    {
        'name': 'write_output',
        'description': 'Write a file for the person.',
        'input_schema': _schema(['filename', 'content'], ['filename', 'content']),
    },
)


def plain(min_window=9_700):
    def prose_call(text):
        body = (text or '').strip().strip('`')
        return body.startswith('{') and body.endswith('}') or '<tool_call' in body

    def classify(instruction, data, options):
        return 'Reply with exactly one of: ' + ', '.join(options), f'{instruction}\n\n{data}'

    def match_label(text, options):
        t = re.sub(r'[^a-z_-]', '', (text or '').strip().lower())
        return next((o for o in options if o.lower() == t), options[0])

    return Kit(PLAIN_TOOLS, min_window, prose_call, classify, match_label, pi_request())
