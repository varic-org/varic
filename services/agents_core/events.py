"""Pi RPC events (docs/json.md) -> timeline steps."""

import json
import re

KEYS = re.compile(
    r'(?<![A-Za-z0-9])(sk-[\w\-]{16,}|[rsp]k_(?:live|test)_\w{10,}|[Bb]earer\s+\S+|gh[pousr]_\w{20,}'
    r'|github_pat_\w{20,}|glpat-[\w\-]{20,}|xox[abposr]-[\w\-]{10,}|AKIA[0-9A-Z]{16}'
    r'|AIza[\w\-]{30,}|npm_[A-Za-z0-9]{30,}|hf_[A-Za-z0-9]{30,}|eyJ[\w\-]{10,}\.[\w\-]{10,}\.[\w\-]+'
    r'|SG\.[\w\-]{16,}\.[\w\-]{16,}|ya29\.[\w\-]{20,}|ATATT[\w\-=]{20,}|lin_api_[A-Za-z0-9]{20,}'
    r'|sbp_[a-f0-9]{30,}|[0-9a-f]{64,}|[0-9A-F]{64,})'
)
PEM = re.compile(
    r'-----BEGIN [A-Z ]*PRIVATE KEY( BLOCK)?-----.*?(-----END [A-Z ]*PRIVATE KEY( BLOCK)?-----|$)',
    re.S,
)

KEYED = re.compile(
    r'(?i)\b([\w.-]*(?:token|secret|passw(?:or)?d|credential|api[_-]?key|oauth)[\w.-]*\s*)([=:]\s*)'
    r'(?!\[redacted\])("[^"\n]*"|\'[^\'\n]*\'|[^\s,;&|)]+)'
)


def scrub(value, secrets=()):
    if isinstance(value, str):
        for s in secrets:
            if s:
                value = value.replace(s, '[redacted]')
        return KEYED.sub(r'\1\2[redacted]', KEYS.sub('[redacted]', PEM.sub('[redacted]', value)))
    if isinstance(value, list):
        return [scrub(v, secrets) for v in value]
    if isinstance(value, dict):
        return {k: scrub(v, secrets) for k, v in value.items()}
    return value


def scrub_step(kind, payload):
    out = scrub(payload)
    if kind == 'approval' and isinstance(payload, dict):
        out.update({k: payload[k] for k in ('text', 'full') if isinstance(payload.get(k), str)})
    return out


def text(content):
    return ''.join(c.get('text', '') for c in content or [] if c.get('type') == 'text')


def map_event(e):
    """(kind, name, payload) for the events worth showing, else None."""
    t = e.get('type')
    if t == 'message_end' and e['message'].get('role') == 'assistant':
        m = e['message']
        if m.get('stopReason') in ('error', 'aborted'):
            return 'error', 'model', {'message': m.get('errorMessage') or m['stopReason']}
        if text(m.get('content')):
            return 'model_text', 'assistant', {'text': text(m['content'])}
    if t == 'tool_execution_start':
        return 'tool_call', e['toolName'], {'id': e['toolCallId'], 'args': e.get('args')}
    if t == 'tool_execution_end':
        out = text((e.get('result') or {}).get('content'))
        return (
            'tool_result',
            e['toolName'],
            {'id': e['toolCallId'], 'text': out, 'error': e.get('isError')},
        )
    if t == 'auto_retry_end' and e.get('success') is False:
        return 'error', 'retry', {'message': e.get('finalError') or 'Pi gave up retrying.'}
    if t == 'response' and e.get('success') is False:
        return 'error', 'pi', {'message': e.get('error') or 'Pi refused the command.'}
    return None


def readable(message):
    """An error codex passes on as the server's JSON (`{"detail": "..."}`): its sentence, and what to
    do when the model is not one the ChatGPT plan runs."""
    try:
        message = json.loads(message).get('detail') or message
    except (ValueError, AttributeError):
        pass
    if 'not supported when using Codex with a ChatGPT account' in str(message):
        message += " Pick a model your ChatGPT plan offers in the agent's settings (Model)."
    return message
