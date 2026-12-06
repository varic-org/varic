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


def clip(text, cap) -> str:
    if len(text) <= cap:
        return text
    head = cap // 2
    return (
        f'{text[:head]}\n[… {len(text) - cap} chars left out …]\n{text[len(text) - (cap - head) :]}'
    )


def scrub_step(kind, payload):
    out = scrub(payload)
    if kind == 'approval' and isinstance(payload, dict):
        out.update({k: payload[k] for k in ('text', 'full') if isinstance(payload.get(k), str)})
    return out


def text(content):
    return ''.join(c.get('text', '') for c in content or [] if c.get('type') == 'text')


def thinking(e):
    """A Pi reply's thinking, as one step, when it thought."""
    m = e.get('message') or {}
    if e.get('type') != 'message_end' or m.get('role') != 'assistant':
        return []
    said = '\n\n'.join(c.get('thinking') or '' for c in m.get('content') or []
                       if c.get('type') == 'thinking').strip()  # fmt: skip
    return [('thinking', 'assistant', {'text': said})] if said else []


def map_event(e, provider=''):
    """(kind, name, payload) for the events worth showing, else None. `provider`: the login
    the turn runs on, named in a vendor's error."""
    t = e.get('type')
    if t == 'message_end' and e['message'].get('role') == 'assistant':
        m = e['message']
        if m.get('stopReason') in ('error', 'aborted'):
            said = readable(m.get('errorMessage') or m['stopReason'], provider)
            return 'error', 'model', {'message': said}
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
        return (
            'error',
            'retry',
            {'message': readable(e.get('finalError') or 'Pi gave up retrying.', provider)},
        )
    if t == 'response' and e.get('success') is False:
        return 'error', 'pi', {'message': e.get('error') or 'Pi refused the command.'}
    return None


CAUSES = (
    (re.compile(r'credit balance is too low|billing_error|insufficient[_ ]quota|exceeded your current quota', re.I),
     'The account is out of credit or quota. Check its plan or billing.'),
    (re.compile(r'\b401\b|unauthoriz|failed to authenticate|not logged in|run /login|invalid[^.\n]{0,20}api key'
                r'|token[^\n]{0,24}expired|authentication[_ ]?(?:failed|error)', re.I),
     'The sign-in was refused or has expired. Sign in again in the agent\'s settings.'),
    (re.compile(r'prompt is too long|context[_ ]length[_ ]exceeded', re.I),
     'This chat is too long for the model. Start a new chat, or ask for a shorter answer.'),
    (re.compile(r'rate[_ ]limit|\b429\b|overloaded', re.I),
     'The provider is busy or limiting requests. Wait a few minutes and send it again.'),
    (re.compile(r'connection refused|econnrefused|provider unavailable', re.I),
     'The provider could not be reached. Check the network, then send it again.'),
)  # fmt: skip


#: Pi's error for a vendor's non-2xx: the status, then the vendor's JSON error as it came.
VENDOR_SAID = re.compile(r'^(\d{3}):? (\{.*\})\s*$', re.S)


#: How much of what the vendor behind a gateway said rides the gateway's own sentence.
UPSTREAM_CAP = 300


def _upstream(error):
    """What the vendor BEHIND a gateway said (`metadata.raw`, its error as JSON or as plain
    words): the gateway's own message for that is only "Provider returned error". '' for none."""
    from llm_core.providers.refusal import _redact, fit_words

    meta = error.get('metadata')
    raw = meta.get('raw') if isinstance(meta, dict) else None
    if not isinstance(raw, str) or not raw.strip():
        return ''
    try:
        inner = json.loads(raw)
        inner = inner.get('error', inner) if isinstance(inner, dict) else None
        said = inner.get('message') if isinstance(inner, dict) else inner
    except ValueError:
        said = None
    said = said if isinstance(said, str) and said.strip() else raw
    return fit_words(_redact(' '.join(said.split())), UPSTREAM_CAP)


def _vendor_said(message, provider):
    """`VENDOR_SAID` as a sentence naming the provider, with its own words; else `message`."""
    from llm_core.providers.base import _who

    found = VENDOR_SAID.match(message)
    try:
        body = json.loads(found[2])
        error = body['error'] if isinstance(body.get('error'), dict) else body
        words = error.get('message')
    except (TypeError, ValueError):
        return message
    if not isinstance(words, str) or not words.strip():
        return message
    who = _who(provider)
    words = ': '.join(w for w in (words.strip(), _upstream(error)) if w)
    return f'{who} answered {found[1]}. In {who}’s words: “{words}”'


def readable(message, provider=''):
    try:
        message = json.loads(message).get('detail') or message
    except (ValueError, AttributeError):
        pass
    if provider and isinstance(message, str):
        message = _vendor_said(message, provider)
    if 'not supported when using Codex with a ChatGPT account' in str(message):
        message += " Pick a model your ChatGPT plan offers in the agent's settings (Model)."
    elif isinstance(message, str):
        for pattern, advice in CAUSES:
            if pattern.search(message):
                return f'{message} {advice}'
    return message
