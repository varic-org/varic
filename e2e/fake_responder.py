"""Varic's answers for the engine's fake model: Test server's probe ("is this model usable"),
answered the way the product's own fake servers answer it, so the probe has one owner —
services/credentials_core/checks/fake_servers_harness.py (its `_calls`, `_ANSWERS`, `_FRUITS`).

Wired in project.json as `fake_model.responder`; the engine calls `respond(request)` after stub
scripts and rules, and answers `ok` when this returns None.
"""

import hashlib
import json
import os
import sys
from collections import Counter

SERVICES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'services')
if SERVICES not in sys.path:
    sys.path.insert(0, SERVICES)

from credentials_core.checks import fake_servers_harness as fsh  # noqa: E402

_asked = Counter()  # how often each exact request was seen: a deterministic "sample"


def _system(body):
    system = body.get('system') or fsh._system(body.get('messages') or [])
    if isinstance(system, list):
        system = ' '.join(str(b.get('text') or '') for b in system if isinstance(b, dict))
    return str(system or '')


def _sample(body, options):
    """The same request draws a different option each time it is repeated, the same sequence
    on every run (sampling, not greedy decoding, without randomness)."""
    key = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    n = _asked[key]
    _asked[key] += 1
    return options[(int(key[:8], 16) + n) % len(options)]


def respond(request):
    body = request['body']
    messages = body.get('messages') or []
    if not messages:
        return None
    tools = [t.get('name') or t.get('function', {}).get('name') for t in body.get('tools') or ()]
    prompt, after_tool = fsh._last_user(messages)
    if after_tool:
        if 'not found' in prompt.lower():
            if 'read_file' in tools:
                return {
                    'text': '',
                    'tool_calls': [{'name': 'read_file', 'arguments': {'path': 'src/settings.py'}}],
                }
            return {'text': f'I could not read that file: {prompt}'}
        return {'text': f'The tool returned: {prompt}'}
    if 'new fruit' in prompt.lower():
        return {'text': _sample(body, fsh._FRUITS)}
    calls = fsh._calls(prompt, tools)
    if calls:
        return {'text': '', 'tool_calls': [{'name': n, 'arguments': a} for n, a in calls]}
    text = fsh._text(prompt, _system(body))
    return None if text == 'ok' else {'text': text}
