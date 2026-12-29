"""One derived output budget, in place of four invented constants.

`max_tokens` is a ceiling on everything the model WRITES — thinking included (plan §8.4:
qwen3:8b at 4096, the number every workflow step used to send, produces a 100% empty answer
and the node reports `done`). And on a server that knows its window, an unreachable ceiling
is not clamped but REFUSED: vLLM 400s on `prompt + max_tokens > max_model_len` (ledger D24).
So the budget is derived, per request, from the window and the prompt — never a constant.

Every number here has its reason attached; none is to be re-derived in a call site.
"""

import json
import re

#: A — a circuit breaker, never a per-model budget. High costs nothing when unused, but it also
#: bounds runaway generation, and the only other wall-clock guard is CHAT_TURN_CEILING_S at
#: 900 s. 32,000 is 8× the old chat value and sits under Anthropic's own warning that thinking
#: past 32k "produces long-running requests that can hit system timeouts" — the SSE-hang shape
#: this repo has been burned by.
CEILING = 32_000

#: B — warn when less than this could remain for the ANSWER. goose floors at 1,024 for prose;
#: our steps write code, and a 200-line file is 2,500+ tokens. A warning threshold, not a cap.
ANSWER_FLOOR = 4_096

#: C — vendors tokenize the same text 10–20% apart, and only the vendor knows how it counts
#: our bytes; `window − prompt` is an estimate, never an identity. Undersize this and D24's
#: vLLM rejection returns, rarer and harder to diagnose.
MARGIN_FRAC = 0.20
MARGIN_MIN = 512

#: The bounded connect-time question (plan §5b Q4, amended at "go"): a fixed simple question
#: asked at `min(room, NEEDS_PROBE_TOKENS)`. A model that finishes inside it is safe on every
#: surface; one that does not has told us it thinks past the budget on a question that costs a
#: well-behaved model ~400–500 tokens (deepseek-flash 426, qwen2.5-coder 493 — plan §8.9).
#: Bounded because the unbounded version takes minutes on qwen3:8b and the connect clock is
#: 25 s — the one model the plan was written around would have read as "unknown".
NEEDS_PROBE_TOKENS = 1_500

#: The one retry's budget, as a multiple of the first: a thinking model that spent its first
#: budget thinking and wrote nothing gets this much more once, before the honest refusal.
RETRY_FACTOR = 4

#: A reply from a user's server arrives only when it is finished, so the request's clock
#: scales with the budget: the slowest rate a server is assumed to write at, and the clock's
#: floor (every vendor's default) and roof (CHAT_TURN_CEILING_S's default).
SLOWEST_RATE = 25
TIMEOUT_MIN_S = 120.0
TIMEOUT_MAX_S = 900.0

#: The tree's one estimator, now in one place (it was `len(content) // 4` in cloud chat and
#: nowhere else). Code and JSON tokenize denser than 4 chars/token — the margin absorbs it on
#: round one, and from round two the SERVER's reported count takes over (`reconcile`).
CHARS_PER_TOKEN = 4

#: A reported prompt count this far under our estimate is not a better estimate — it is
#: evidence the server silently dropped part of the prompt (D23: Ollama reports what SURVIVED
#: truncation, 2,047 for a ~7,900-token prompt). Honest servers land within the tokenizer
#: margin: llama.cpp 7,038 and DeepSeek 7,060 for the same prompt.
SUSPICIOUS_BELOW = 0.6
#: …and only once the prompt is big enough for the comparison to mean anything: chars÷4 can
#: be 40% off on a two-line prompt without anything having been dropped, and silent
#: truncation only exists where a prompt is near a window — thousands of tokens, never tens.
SUSPICION_MIN_EST = 2_000

#: The stop reasons that mean "the output budget ran out", in every vendor's spelling —
#: Anthropic's `max_tokens`, OpenAI's `length`, Google's `MAX_TOKENS`. A set, not a branch on
#: a vendor name: the loops ask `exhausted(result.stop_reason)` and never who answered.
EXHAUSTED = frozenset({'max_tokens', 'length', 'MAX_TOKENS'})

#: The sentences the loops speak (plan §5c). Each fits through chat's sanitizer (R256):
#: under 200 chars, none of its leaky words ("token" included — hence "budget").
NO_ROOM = (
    'This conversation is larger than your server’s context window. '
    'Start a new one, or raise the window.'
)
CUT_OFF = '[cut off at the output limit — raise the output or context limit on the server]'
NOTHING_RETURNED = (
    '{who} returned nothing — no text and no tool call. Try again, or pick another model.'
)
#: Said ONCE to a model that ended a turn with nothing written — measured 2026-10-20: Qwen3.6 on
#: mlx_lm thought after three tool rounds and stopped before a word, and chat saved it empty.
NUDGE_ANSWER = (
    'You stopped without writing an answer. Write your answer now, in prose, from what you '
    'have already read.'
)
TRUNCATION_NOTE = (
    '[your server reported a far smaller prompt than was sent — it may have silently '
    'dropped the start of this conversation]'
)

#: What a measured model's fit is called, computed ONCE at connect (`compat.measure`) so no
#: screen re-derives the arithmetic in another language. `ok` says nothing to anyone.
FIT_OK = 'ok'
FIT_TIGHT = 'tight'  # it finished, but window − its need leaves less than ANSWER_FLOOR


def exhausted(stop_reason):
    return str(stop_reason or '') in EXHAUSTED


def _entry(model, compat):
    """The connect's record for `model` (its name without the `endpoint/` prefix), or {}."""
    from .catalog import model_catalog_gen as _catalog

    bare = str(model or '').removeprefix(_catalog.ENDPOINT_PREFIX)
    record = compat if isinstance(compat, dict) else {}
    entry = (record.get('models') or {}).get(bare)
    return entry if isinstance(entry, dict) else {}


def window_for(model, compat=None):
    """The window a request for `model` should be budgeted against, or None.

    A connected server's own measurement first (`compat['models'][name]['window']`, the name
    without the `endpoint/` prefix); else the checked-in catalog's `context_window` for a
    hosted row; else None — which is "the server would not say", and the ceiling alone."""
    from .catalog import model_catalog_gen as _catalog

    window = _entry(model, compat).get('window')
    if isinstance(window, int) and window > 0:
        return window
    for row in _catalog.MODEL_CATALOG:
        if row.get('id') == str(model or ''):
            window = row.get('context_window')
            return window if isinstance(window, int) and window > 0 else None
    return None


def facts_for(model, compat=None):
    """`{window, wire, accepts}` for `model` from the connect's record — the three facts
    a request on a user's server is shaped by. Empty / None where nobody said."""
    record = compat if isinstance(compat, dict) else {}
    return {
        'window': window_for(model, compat),
        'wire': str(record.get('wire') or ''),
        'accepts': tuple(
            a for a in (_entry(model, compat).get('accepts') or ()) if isinstance(a, str)
        ),
    }


def thinking_spend(model, compat=None):
    """What `model` may spend thinking before it answers, from Test server's simple question
    (`needs`, `needs_tokens`): its measured count when it finished; `CEILING` when it did not
    (`exceeded`, `slow` — it thinks past the question's budget); `NEEDS_PROBE_TOKENS` when
    nothing was measured. A floor, never a forecast: a long prompt makes a thinker think more,
    which is what the one retry (`server_budgets`) is for."""
    entry = _entry(model, compat)
    needs, count = entry.get('needs'), entry.get('needs_tokens')
    if needs is None:
        return NEEDS_PROBE_TOKENS
    if needs == 'fits' and isinstance(count, int) and count >= 0:
        return count
    return CEILING


def server_budgets(asked, window, prompt_est, spend):
    """The budgets one tool-free call on a USER'S server tries, in order → `(budgets, refusal)`.

    A known window: everything it leaves (`budget_for`), once — there is no larger budget to
    retry with. An unknown one: the answer room the surface `asked` for plus the thinking the
    model was measured to `spend`, then — only if that is spent on thinking with nothing
    written — `RETRY_FACTOR` times it, both under `CEILING`. A server stops when it is done,
    so a generous budget costs a model that answers early nothing."""
    if window is not None:
        room, refusal = budget_for(window, prompt_est)
        return (room,), refusal
    first = min(CEILING, asked + spend)
    retry = min(CEILING, first * RETRY_FACTOR)
    return ((first, retry) if retry > first else (first,)), None


def timeout_for(max_tokens):
    """The clock one call on a user's server gets for `max_tokens`: a reply is sent only when
    it is finished, so the clock has to cover writing the whole budget at `SLOWEST_RATE`."""
    return min(TIMEOUT_MAX_S, max(TIMEOUT_MIN_S, max_tokens / SLOWEST_RATE))


def fit(window, needs, needs_tokens, prompt_est=0):
    """The connect-time verdict for one measured model → FIT_OK / FIT_TIGHT / the finding
    itself (`exceeded`, `slow`) / None when nothing was measured."""
    if needs is None:
        return None
    if needs != 'fits':
        return needs
    return FIT_TIGHT if too_small(window, prompt_est, needs_tokens) else FIT_OK


def estimate(*parts):
    """chars ÷ 4 across strings, dicts and lists (json-dumped). Round one's only source."""
    chars = 0
    for part in parts:
        if part is None:
            continue
        # `default=str`: a transcript may hold SDK objects (a content block from the
        # Anthropic client) — their repr is close enough for an estimate the margin absorbs.
        chars += len(part) if isinstance(part, str) else len(json.dumps(part, default=str))
    return chars // CHARS_PER_TOKEN


def budget_for(window, prompt_est):
    """Output budget for one request → `(max_tokens, refusal)`.

    `window` is None when the server would not say — then the ceiling alone applies and
    behaviour is unchanged from a hosted vendor's. `refusal` is `'no_room'` when the prompt
    and its margin already fill the window: refuse BEFORE the wire, with `NO_ROOM`."""
    if window is None:
        return CEILING, None
    margin = max(MARGIN_MIN, int(prompt_est * MARGIN_FRAC))
    room = window - prompt_est - margin
    if room <= 0:
        return 0, 'no_room'
    return min(CEILING, room), None


def too_small(window, prompt_est, needs_tokens):
    """The connect-time warning: would this model's measured need plus a floor for the
    answer fit in what the window leaves? Unknown on either side is NOT "no"."""
    if window is None or needs_tokens is None:
        return False
    room, _ = budget_for(window, prompt_est)
    return room < needs_tokens + ANSWER_FLOOR


def reconcile(estimated, reported, watch=True):
    """After a round: what the NEXT round's estimate builds on, and whether the server's
    count looks like silent truncation → `(base, suspicious)`.

    `reported` is the server's total prompt count for the round just answered (uncached +
    cache read + cache write on a caching wire). Honest servers report the true count, which
    beats chars÷4 — so it becomes the base. A count far below our own estimate is the D23
    signature: keep OUR estimate and say so. Zero or absent reports nothing.

    `watch` is whether silent truncation is even possible here — a USER'S server (the
    registry's `endpoint-target` capability, never a vendor name). A hosted vendor refuses an
    over-long prompt outright, so its count is simply the better number."""
    if not reported or reported <= 0:
        return estimated, False
    if watch and estimated >= SUSPICION_MIN_EST and reported < estimated * SUSPICIOUS_BELOW:
        return estimated, True
    return reported, False


#: How a chat is sized against the window of the model picked for the turn (`chat_sizing`).
#: An unknown window is sized as a small one, so nothing is sent a modest server could not take.
WINDOW_ASSUMED = 32_000
#: Held back for the turn itself: the answer and this turn's own tool work. Never more than
#: half the window, so a small model still carries the chat.
RESERVE_MIN = 16_000
RESERVE_FRAC = 0.25
#: The most history any model is sent, however large its window: past this a long chat is
#: slow and dear for little gain.
HISTORY_MAX = 200_000
#: The newest part of a chat, kept word for word when the older part is summarised.
KEEP_RECENT_MAX = 20_000
KEEP_RECENT_FRAC = 0.10
#: A summarised chat goes back to its full history only once that history fills less than
#: this share of its allowance, so it does not flip between the two every turn.
RESTORE_FRAC = 0.8


def chat_sizing(window, overhead=0):
    """How a chat fits `window` (None = unknown) when its instructions and tools take
    `overhead`. `threshold` is the WHOLE prompt (instructions + tools + history) past which
    the history is summarised; `history_cap` is what that leaves the history, and is zero or
    less when the instructions and tools alone do not fit. `keep_recent` is how much of the
    newest history stays word for word."""
    known = isinstance(window, int) and window > 0
    used = window if known else WINDOW_ASSUMED
    reserve = min(max(RESERVE_MIN, int(used * RESERVE_FRAC)), used // 2)
    threshold = min(used - reserve, overhead + HISTORY_MAX)
    return {
        'window_known': known,
        'window_used': used,
        'reserve': reserve,
        'threshold': threshold,
        'history_cap': threshold - overhead,
        'keep_recent': min(KEEP_RECENT_MAX, int(used * KEEP_RECENT_FRAC)),
    }


#: How servers say a request was bigger than the model's window, in their own words.
_OVERFLOW = re.compile(
    r'prompt is too long|prompt too long|context_length_exceeded|exceed_context_size'
    r'|maximum context length|max context length|exceeds? the (?:available )?context'
    r'|input token count|maximum model length|input is too long|input length exceeds'
    r'|too large for model with|exceeds? context limit',
    re.IGNORECASE,
)
#: Words that put the ANSWER's budget in the refusal: then the request is too long only
#: when its prompt alone is over the window, which the server's own numbers say.
_OUTPUT = re.compile(
    r'max_tokens|max_completion_tokens|max_output_tokens|output tokens|completion tokens'
    r'|in the completion',
    re.IGNORECASE,
)
_WINDOW_SAID = re.compile(r'context length is (\d+)', re.IGNORECASE)
#: Every part of the prompt a server counts out: the messages and the tool definitions.
_PROMPT_SAID = re.compile(
    r'(\d+) (?:in the (?:messages|functions|tools)|of (?:text|tool) input)', re.IGNORECASE
)
#: "input + answer budget > window", as one server states its limit.
_SUM_SAID = re.compile(r'(\d+) \+ \d+ > (\d+)')


def said_window(exc):
    """The window a server named when it refused a request for not fitting it ("maximum
    context length is 1048576 tokens"), or None where it named none."""
    text = str(exc)
    body = getattr(exc, 'body', None)
    if isinstance(body, dict):
        text += json.dumps(body, default=str)
    found = _WINDOW_SAID.search(text)
    return int(found.group(1)) if found else None


def _prompt_alone_over(text):
    summed = _SUM_SAID.search(text)
    if summed:
        return int(summed.group(1)) >= int(summed.group(2))
    window, parts = _WINDOW_SAID.search(text), _PROMPT_SAID.findall(text)
    return bool(window and parts and sum(map(int, parts)) >= int(window.group(1)))


def is_overflow(exc):
    """Whether `exc` is a server refusing a request for not fitting the model's window —
    or our own refusal to send one (`NO_ROOM`). A refusal of the answer's budget is not."""
    if getattr(exc, 'overflow', False):
        return True
    text = str(exc)
    body = getattr(exc, 'body', None)
    if isinstance(body, dict):
        text += json.dumps(body, default=str)
    if NO_ROOM in text:
        return True
    if not _OVERFLOW.search(text):
        return False
    return not _OUTPUT.search(text) or _prompt_alone_over(text)


def reported(result):
    """The whole prompt one round's answer says it was sent: uncached + cache read + cache
    write (disjoint on a caching wire), in either spelling a round or a response's `usage`
    carries. 0 when it said nothing."""
    usage = getattr(result, 'usage', None) or result
    return sum(
        int(getattr(usage, name, None) or 0)
        for name in (
            'input_tokens',
            'cache_read',
            'cache_write',
            'cache_read_input_tokens',
            'cache_creation_input_tokens',
        )
    )


def measure(seen, result):
    """Count one answered round into `seen` (None = nobody asked). The FIRST round's prompt
    is kept: instructions, tools and history, which is what the next turn starts from — later
    rounds add this turn's tool results, which are never sent again. `cached` sums the input
    the vendor read from its cache."""
    if seen is None:
        return
    if not seen.get('rounds'):
        seen['first'] = reported(result) or None
    seen['rounds'] = seen.get('rounds', 0) + 1
    seen['cached'] = seen.get('cached', 0) + (getattr(result, 'cache_read', None) or 0)


def history_chars(window):
    """How many characters of TRANSCRIPT a window can carry — half of it, the other half
    being the system prompt, the tool schemas, this turn's tool results and the answer.
    None when the window is unknown, which leaves the caller's own cap in force (D12)."""
    if window is None:
        return None
    return max(0, (window // 2) * CHARS_PER_TOKEN)


class Turn:
    """One turn's budget, round by round.

    Round one budgets against chars÷4 of everything on the wire; every later round
    builds on what the server REPORTED for the previous one (`reconcile`) plus what the
    loop appended since — the tool results that sit outside every transcript guard (D12).
    `suspicious` latches when a reported count looks like silent truncation (D23)."""

    def __init__(self, window, *parts, watch=True):
        self.window = window
        self.est = estimate(*parts)
        self.watch = watch  # a user's own server: the one place a count can be fabricated
        self.suspicious = False
        self.last_stop = ''

    def max_tokens(self):
        """`(max_tokens, refusal)` for the next round — `refusal` is `'no_room'` (say `NO_ROOM`)."""
        return budget_for(self.window, self.est)

    def after(self, result, *appended):
        """Fold one round's answer in: the server's count replaces the estimate where it
        is honest; `appended` is what the loop added to the transcript for the next round."""
        base, suspicious = reconcile(self.est, reported(result), self.watch)
        self.suspicious = self.suspicious or suspicious
        self.est = base + estimate(*appended)
        self.last_stop = str(getattr(result, 'stop_reason', '') or '')

    def notes(self):
        """What to append to the turn's text: the cut-off note when the last round hit the
        budget, the truncation note when a count looked fabricated. Empty when neither."""
        out = []
        if exhausted(self.last_stop):
            out.append(CUT_OFF)
        if self.suspicious:
            out.append(TRUNCATION_NOTE)
        return out


#: The most of one web page a tool result carries, and the least: a page is worth reading only
#: if a real part of it arrives, and no single result may take more than an eighth of a window.
PAGE_CHARS_MAX = 40_000
PAGE_CHARS_MIN = 4_000


def page_chars(window):
    """How much of a web page one `web_fetch` hands a model with this window (None = unknown)."""
    if not window:
        return PAGE_CHARS_MAX
    return max(PAGE_CHARS_MIN, min(PAGE_CHARS_MAX, (window // 8) * CHARS_PER_TOKEN))
