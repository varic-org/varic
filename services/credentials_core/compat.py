"""What a connected server can actually CARRY — asked at connect, recorded per model, never a
refusal.

A green connection used to mean "it listed models and answered one token". It said nothing
about whether a real turn could run: the window the model is SERVED with (Ollama defaults to
4,096 under 24 GB of VRAM, 10× under what the model was trained for), whether this model's
chat template translates a tool call (per MODEL, not per server — ledger D3), and how much of
a budget it burns thinking before it writes a word (15× apart between models — plan §8.9).
Every one of those was measured on a real box after the connection had tested green.

FOUR QUESTIONS PER MODEL, in this order, under the ONE connect clock:

    Q3  TOOLS    one inference call — the question `serverprobe` used to ask of one model.
                 First, because it is what LOADS the model, and Q1 needs it loaded.
    Q1  WINDOW   free GETs, first hit wins, all optional. The SERVED value, never the
                 trained one. Ollama's `/api/ps` lists loaded models only — empty cold,
                 checked 2026-09-18 — which is why it is asked after Q3.
    Q2  ACCEPTS  free, where a server volunteers it (llama.cpp `/props`).
    Q4  NEEDS    one BOUNDED inference call: a fixed simple question at
                 `min(room, NEEDS_PROBE_TOKENS)`. A model that finishes is `fits` and its
                 count is recorded; one that spends the budget without finishing is
                 `exceeded`; one the clock cuts off is `slow`. All three are FINDINGS.
                 Unbounded, this takes minutes on qwen3:8b and the clock is 25 s — the one
                 model the plan was written around would have read as "unknown", and
                 unknown warns nobody.

MODELS ARE MEASURED IN LISTING ORDER UNTIL THE CLOCK IS SPENT. A model absent from the
record is UNKNOWN — `modelcaps`' rule, one question over — and unknown refuses nothing and
warns nobody. Nothing here can reach `Verdict.error`; the connection was proven before this
ran. The record is keyed by model from day one because the window is per loaded model on
Ollama, and because every later reshape of the desktop store is backward-fatal under an OTA
rollback (D20).

IT BORROWS `serverprobe`'s CLOCK, like `modelcaps`: the budget that matters is the whole
connect conversation's, and a pass that started its own would hold a request thread for a
sum nobody added up.
"""

import re
import time
from datetime import datetime, timezone

from llm_core import budget as _budget

from . import bounded, urlguard

#: Where each server keeps the window it actually SERVES — never the same route, never the
#: same field (plan §8.8). Tried in this order; the first that answers for the model wins.
#: LM Studio is asked first because its listing types every model in one request.
_WINDOW_ROUTES = (
    ('api/v0/models', '/api/v0/models'),  # LM Studio: data[].loaded_context_length (served)
    ('props', '/props'),  # llama.cpp: default_generation_settings.n_ctx (+ chat_template_caps)
    ('models', '/v1/models'),  # vLLM: data[].max_model_len
    ('api/ps', '/api/ps'),  # Ollama: models[].context_length — LOADED models only
)
#: The two routes the real calls use; match `serverprobe.MESSAGES_PATH` / `CHAT_PATH` and
#: `providers/wire_messages` / `wire_chat`. Which one this server speaks is the probe's
#: finding (`serverprobe._serves`), handed in as `wire`.
_MESSAGES_PATH = '/v1/messages'
_CHAT_PATH = '/v1/chat/completions'
_WIRE_CHAT = 'chat-completions'  # spelled once more here to keep the import one-way

#: A server that REFUSES rather than clamps names its ceiling in the 400 (vLLM: "This model's
#: maximum context length is 128000 tokens"). One failed request teaches the window.
_CEILING_IN_A_REFUSAL = re.compile(r'maximum context length is (\d+)', re.IGNORECASE)

#: Q4's three findings. `fits` carries a count; the other two carry the finding itself.
FITS = 'fits'
EXCEEDED = 'exceeded'
SLOW = 'slow'

#: Q4's question. Fixed, simple, and the same for every server so the numbers compare: a
#: well-behaved model answers it in a few hundred tokens; a verbose thinker does not finish.
NEEDS_QUESTION = 'In two or three sentences: what is a unit test, and why does a team write them?'

#: The tool probe's payload — moved here whole from `serverprobe` (#718 removed the forced
#: choice; the reasons stay there beside the vocabulary the answer is spelled in).
_PROBE_TOOL = {
    'name': 'ping',
    'description': 'Reply that you are here.',
    'input_schema': {'type': 'object', 'properties': {'text': {'type': 'string'}}},
}
_PROBE_PROMPT = 'Call the ping tool with the text hi.'
#: Big enough to hold a tool call AFTER the model has thought. 16 was not (a real call spent
#: 41 output tokens); 128 was not either — Qwen3.6-35B on an MLX server spent all 128 on its
#: thinking and stopped at `length` with no call, and the probe wrote `no-tools` for a server
#: that calls the tool in 4 s at 1500 (measured 2026-10-17). The budget is the smallest one
#: production uses for a tool round, so the probe asks the question the product asks.
_PROBE_MAX_TOKENS = 1500


def measure(base_url, headers, models, until, listing=None, wire='', read_headers=None):
    """The compatibility record for this server → `{'measured_at', 'models': {id: {...}}}`.

    `headers` are the wire's own, `read_headers` those for the window routes (else the same);
    `until` is the whole conversation's deadline; `listing` is the parsed `/v1/models` body the probe already fetched, read here for vLLM's
    `max_model_len` so that route is never dialled twice. Each model's entry holds `tools`,
    `window`, `window_source`, `accepts`, `needs`, `needs_tokens`, `verdict`; anything the
    clock did not reach is absent, and absent is unknown."""
    record = {}
    chat = wire == _WIRE_CHAT
    for model in models:
        if time.monotonic() >= until:
            break
        entry = {'tools': _tool_support(base_url, headers, model, until, chat)}
        window, source, accepts = _window(base_url, read_headers or headers, model, until, listing)
        if chat:
            # THE LEVER THE MESSAGES WIRE LACKS (plan §8.6): on this wire the open-weight
            # servers take a thinking switch. Discovered per server, never assumed — the
            # field is not uniform (llama.cpp / vLLM `chat_template_kwargs.enable_thinking`).
            accepts = sorted(set(accepts) | _thinking_controls(base_url, headers, model, until))
        entry.update(window=window, window_source=source, accepts=accepts)
        needs, count, named = _needs(base_url, headers, model, window, until, chat)
        if window is None and named is not None:
            entry.update(window=named, window_source='refusal')
        entry.update(
            needs=needs,
            needs_tokens=count,
            # The verdict a screen shows, computed ONCE here so no client re-derives the
            # formula in another language: `ok` says nothing; the rest each earn a sentence.
            verdict=_budget.fit(entry['window'], needs, count),
        )
        record[model] = entry
    # timezone.utc, not datetime.UTC (3.11+): a box imports this on its distro's 3.10.
    now = datetime.now(timezone.utc)  # noqa: UP017
    return {'measured_at': now.isoformat(timespec='seconds'), 'models': record}


def _tool_support(base_url, headers, model, until, chat=False):
    """`TOOLS` / `NO_TOOLS` / `TOOL_SUPPORT_UNKNOWN` for one MODEL — never a refusal.

    `NO_TOOLS` is the only answer anything acts on, so it is returned ONLY for a 200 carrying
    a message with no `tool_use` block. Every other shape — a transport failure, a spent
    budget, a 400 at a server that dislikes the `tools` key, a body that is not a message —
    is unknown, which warns nobody. The vocabulary is published from `serverprobe.py` (a
    browser test regexes it off that file), which imports this module — hence lazy."""
    import httpx

    from . import serverprobe as vocab

    payload = {
        'model': model,
        'max_tokens': _PROBE_MAX_TOKENS,
        'messages': [{'role': 'user', 'content': _PROBE_PROMPT}],
        'tools': [_chat_tool(_PROBE_TOOL)] if chat else [_PROBE_TOOL],
    }
    try:
        status, body = bounded.post(
            urlguard.probe_url(base_url, _CHAT_PATH if chat else _MESSAGES_PATH),
            headers,
            payload,
            until,
        )
    except (bounded.TooLarge, bounded.OutOfTime, httpx.HTTPError, httpx.InvalidURL):
        return vocab.TOOL_SUPPORT_UNKNOWN
    if status != 200:
        return vocab.TOOL_SUPPORT_UNKNOWN
    reply = _parse(body, chat)
    if reply is None:
        return vocab.TOOL_SUPPORT_UNKNOWN
    if reply.calls:
        return vocab.TOOLS
    if reply.exhausted:
        # The budget ran out before the model said anything — thinking, usually. That is
        # not a reply with no tool call in it; it is no reply. Unknown, which warns nobody
        # and withdraws nothing (a `no-tools` here cost a tool-capable server every tool).
        return vocab.TOOL_SUPPORT_UNKNOWN
    return vocab.NO_TOOLS


def _thinking_controls(base_url, headers, model, until):
    """Which thinking switch this server ACCEPTS on the chat wire: one tiny request per
    candidate field, a 200 means accepted. Unknown is the empty set, which switches nothing."""
    import httpx

    found = set()
    for name, field in (('enable_thinking', {'chat_template_kwargs': {'enable_thinking': False}}),):
        if time.monotonic() >= until:
            break
        payload = {'model': model, 'max_tokens': 1, 'messages': [{'role': 'user', 'content': 'hi'}]}
        payload.update(field)
        try:
            status, _ = bounded.post(
                urlguard.probe_url(base_url, _CHAT_PATH), headers, payload, until
            )
        except (bounded.TooLarge, bounded.OutOfTime, httpx.HTTPError, httpx.InvalidURL):
            continue
        if status == 200:
            found.add(name)
    return found


def _chat_tool(tool):
    """Our tool definition in the chat wire's `function` envelope (matches `wire_chat`)."""
    return {
        'type': 'function',
        'function': {
            'name': tool['name'],
            'description': tool.get('description', ''),
            'parameters': tool['input_schema'],
        },
    }


def _window(base_url, headers, model, until, listing=None):
    """`(window, source, accepts)` from the first route that names this model's SERVED window;
    `(None, None, [])` when none does — proxies strip these routes, and unknown is legitimate."""
    for source, path in _WINDOW_ROUTES:
        if time.monotonic() >= until:
            break
        if source == 'models':
            parsed = listing  # already fetched by the probe; never dialled a second time
        else:
            try:
                status, body = bounded.get(urlguard.probe_url(base_url, path), headers, until)
            except Exception:
                continue
            if status != 200:
                continue
            parsed = bounded.loads(body)
        if not isinstance(parsed, dict):
            continue
        window, accepts = _READERS[source](parsed, model)
        if window:
            return window, source, accepts
    return None, None, []


def _lmstudio(parsed, model):
    for row in _rows(parsed, 'data'):
        if row.get('id') == model:
            return _int(row.get('loaded_context_length')), []
    return None, []


def _llamacpp(parsed, model):
    settings = parsed.get('default_generation_settings')
    window = _int(settings.get('n_ctx')) if isinstance(settings, dict) else None
    caps = parsed.get('chat_template_caps')
    accepts = sorted(k for k, v in caps.items() if v is True) if isinstance(caps, dict) else []
    return window, accepts


def _vllm(parsed, model):
    for row in _rows(parsed, 'data'):
        if row.get('id') == model:
            return _int(row.get('max_model_len')), []
    return None, []


def _ollama(parsed, model):
    for row in _rows(parsed, 'models'):
        if model in (row.get('name'), row.get('model')):
            return _int(row.get('context_length')), []
    return None, []


_READERS = {'api/v0/models': _lmstudio, 'props': _llamacpp, 'models': _vllm, 'api/ps': _ollama}


def _needs(base_url, headers, model, window, until, chat=False):
    """Q4 → `(finding, output_tokens, window_named_in_a_refusal)`.

    Asked at `min(room, NEEDS_PROBE_TOKENS)` where `room` is the budget formula's answer for
    this window and this question — so a server with a known window is never asked for more
    than it can hold (D24), and a server with no window is asked the bounded amount."""
    import httpx

    cap = _budget.NEEDS_PROBE_TOKENS
    if window is not None:
        room, refusal = _budget.budget_for(window, _budget.estimate(NEEDS_QUESTION) + 32)
        if refusal:
            return EXCEEDED, None, None  # no room even for the question: too small, period
        cap = min(cap, room)
    payload = {
        'model': model,
        'max_tokens': cap,
        'messages': [{'role': 'user', 'content': NEEDS_QUESTION}],
    }
    try:
        status, body = bounded.post(
            urlguard.probe_url(base_url, _CHAT_PATH if chat else _MESSAGES_PATH),
            headers,
            payload,
            until,
        )
    except (bounded.OutOfTime, httpx.ReadTimeout):
        # The clock, or a read that outlived it: either way the model did not answer a
        # simple question in the time a person waits behind the Test button. A FINDING.
        # Measured 2026-09-18: qwen3:8b on this Mac loads cold in ~10 s and thinks before
        # its first byte — the very model the plan is about read as null until this.
        return SLOW, None, None
    except (bounded.TooLarge, httpx.HTTPError, httpx.InvalidURL):
        return None, None, None
    if status != 200:
        named = _CEILING_IN_A_REFUSAL.search(
            body.decode('utf-8', 'replace') if isinstance(body, (bytes, bytearray)) else str(body)
        )
        return None, None, (int(named.group(1)) if named else None)
    reply = _parse(body, chat)
    if reply is None:
        return None, None, None
    if reply.exhausted:
        # Cut off mid-answer, or all thinking and no words: it did not finish (D2's shape).
        return EXCEEDED, None, None
    if not reply.text.strip():
        return None, None, None
    return FITS, reply.out_tokens or None, None


def _parse(body, chat):
    """One reply read the way Test server reads it (`checks.wireshape.parse`), or None. Lazy:
    the `checks` package imports this module."""
    from .checks import wireshape

    return wireshape.parse(bounded.loads(body), chat)


def _rows(parsed, key):
    data = parsed.get(key)
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def _int(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None
