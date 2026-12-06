from __future__ import annotations

import functools
import json
import re

import requests

from llm_core.providers.base import is_pass

from . import providers
from .credresolve import model_keys, route_for

#: The Decisions APIs a project can use, in Automatic's order, from the registry
#: (`providers.deciders`). Served on the project, so the settings card renders from it.
OPTIONS = providers.deciders()
_BY_PROVIDER = {o['provider']: o['id'] for o in OPTIONS}
JEV, LUNA = _BY_PROVIDER['openrouter'], _BY_PROVIDER['openai']
TIMEOUT = 20
TOOL_CONTEXT = (
    'A coding agent is working in its repository, which is its working folder. It wants '
    'to make this tool call.'
)
ROUTINE = (
    'May this tool call run without asking the person? Yes only when it is routine work on the '
    'repository: it stays inside the working folder, can be undone (git tracks it), publishes '
    'nothing, sends no data or secrets out, touches no credentials, production systems, money, '
    'or shared channels, and needs no sudo.'
)


def check(value: str) -> str:
    """A storable Project.decision_model, or a ValueError naming what is wrong."""
    value = (value or '').strip()
    if value in ('', *(o['id'] for o in OPTIONS)) or re.fullmatch(r'llm:[a-z]+/\S+', value):
        return value
    raise ValueError('Pick Jev, gpt-6-luna, or llm:<provider>/<model>.')


def which(project, workspace=None) -> tuple[str, str, str]:
    """(kind, key, model) for this project (None: its workspace's keys and the default model);
    kind '' when it has nothing to decide with."""
    keys = model_keys(project, workspace=workspace)
    chosen = getattr(project, 'decision_model', '') or ''
    if chosen.startswith('llm:'):
        provider, model = chosen[4:].split('/', 1)
        return ('llm', keys.get(provider, ''), chosen[4:]) if keys.get(provider) else ('', '', '')
    for o in OPTIONS:
        if chosen in ('', o['id']) and _decides(keys.get(o['provider'])):
            return o['id'], keys[o['provider']], o['id']
    return '', '', ''


def _decides(key) -> bool:
    """A key the Decisions APIs take: a team pass is good only at Varic's proxy, which does not
    open them."""
    return bool(key) and not is_pass(key)


def _post(url, key, body):
    resp = requests.post(
        url, json=body, timeout=TIMEOUT, headers={'Authorization': f'Bearer {key}'}
    )
    data = resp.json()
    if resp.status_code >= 400 or 'error' in data:
        raise ValueError(f'The decision model refused: {json.dumps(data.get("error", data))[:200]}')
    return data


def _answers(fn):
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f'The decision model did not answer: {str(exc)[:200]}') from exc

    return wrapped


def _second(project, workspace=None) -> tuple[str, str, str]:
    keys, first = model_keys(project, workspace=workspace), which(project, workspace)[0]
    for o in OPTIONS:
        if o['id'] != first and _decides(keys.get(o['provider'])):
            return o['id'], keys[o['provider']], o['id']
    return '', '', ''


@_answers
def choice(
    project, instructions: str, options: dict, text: str, second=False, workspace=None
) -> tuple[str | None, float]:
    """One of `options` (name -> description) for `text`, with its confidence; (None, 0) when
    none fits. 'none' is always on offer. `second`: ask another model than the project's own,
    and get (None, 0) when there is none."""
    kind, key, model = _second(project, workspace) if second else which(project, workspace)
    if second and not kind:
        return None, 0
    options = {**options, 'none': 'None of the above clearly fits.'}
    if kind == JEV:
        a = _post('https://openrouter.ai/api/alpha/decisions', key, {
            'model': 'typesafe/jev-1.13', 'state': {'message': text},
            'questions': {'pick': {'type': 'choice', 'instructions': instructions, 'criteria': options}},
        })['answers']['pick']  # fmt: skip
        pick, confidence = a.get('choice'), a.get('confidence', 0)
    elif kind == LUNA:
        a = _post('https://api.openai.com/v1/decisions', key, {
            'model': LUNA, 'input': text,
            'questions': [{'type': 'choice', 'name': 'pick', 'instructions': instructions,
                           'choices': [{'value': k, 'description': v} for k, v in options.items()]}],
        })['answers'][0]  # fmt: skip
        pick, confidence = a.get('choice'), a.get('confidence', 0)
    elif kind == 'llm':
        listed = '\n'.join(f'- {k}: {v}' for k, v in options.items())
        got = _llm(model, key, f'{instructions}\n\nOptions:\n{listed}\n\nMessage: {text}\n\nAnswer only '
                   'with JSON: {"choice": <one option name>, "confidence": <0 to 1>}')  # fmt: skip
        pick, confidence = got.get('choice'), float(got.get('confidence') or 0)
    else:
        raise ValueError(
            'No decision model: add an OpenRouter or OpenAI key in Settings → AI providers.'
        )
    return (pick, confidence) if pick in options and pick != 'none' else (None, confidence)


@_answers
def predicate(project, instructions: str, fields: dict, workspace=None) -> float:
    """The probability that `instructions` (a yes/no question) holds for `fields`."""
    kind, key, model = which(project, workspace)
    if kind == JEV:
        return _post('https://openrouter.ai/api/alpha/decisions', key, {
            'model': 'typesafe/jev-1.13', 'state': fields,
            'questions': {'yes': {'type': 'noul', 'instructions': instructions}},
        })['answers']['yes'].get('noul', 0)  # fmt: skip
    text = '\n'.join(f'{k}: {v}' for k, v in fields.items())
    if kind == LUNA:
        a = _post('https://api.openai.com/v1/decisions', key, {
            'model': LUNA, 'input': text,
            'questions': [{'type': 'predicate', 'name': 'yes', 'instructions': instructions}],
        })['answers'][0]  # fmt: skip
        return a.get('probability', 0) if a.get('type') == 'predicate' else 0.0
    if kind == 'llm':
        got = _llm(
            model,
            key,
            f'{text}\n\n{instructions}\nAnswer only with JSON: {{"yes": <probability 0 to 1>}}',
        )
        return float(got.get('yes') or 0)
    raise ValueError(
        'No decision model: add an OpenRouter or OpenAI key in Settings → AI providers.'
    )


def _llm(model, key, prompt) -> dict:
    from llm_core.providers import vendor_complete

    # The whole `<provider>/<id>`: the vendor takes its own prefix off, once, so a gateway's
    # `anthropic/claude-x` reaches it intact (`vendor_complete.wire_model`).
    provider = model.split('/', 1)[0]
    text = vendor_complete.complete(provider, model, key, prompt, max_tokens=300, timeout=TIMEOUT,
                                    base_url=route_for(provider, key, root=True) or None).text  # fmt: skip
    found = re.search(r'\{[^{}]*\}', text or '')
    try:
        return json.loads(found.group(0)) if found else {}
    except ValueError:
        return {}
