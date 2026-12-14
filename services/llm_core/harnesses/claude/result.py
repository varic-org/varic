"""What one model turn hands back.

Split out of agent_sdk.py (500-line file-size ratchet) so sdk_warm.py can annotate
`-> TurnResult` by direct import. Reaching it through `sdk_ns` would not do: a return
annotation is evaluated when the class body runs — i.e. while agent_sdk.py is still
part-way through its own import — and the late-bound lookup would raise AttributeError
before `TurnResult` exists.

WHICH MEANS THIS MODULE MUST STAY IMPORTABLE ON ITS OWN. It was a leaf with no imports
at all until 2026-09-02, when `turn_result` below took the auth belt; the one name it
now reaches for come from `sdk_auth`, `scrub` and `providers.base`, none of which imports
a harness. So the family is still a DAG with no path back to
agent_sdk.py, and sdk_warm's direct import is still safe. Anything that would import
agent_sdk (or a sibling that does) may NOT be added here — it would deadlock the import
that makes `-> TurnResult` legal.

agent_sdk.py re-exports it, so `from orchestrator.llm.agent_sdk import TurnResult`
(tape.py and a dozen test modules) keeps resolving.
"""

import logging

from ...budget import is_overflow
from ...providers.base import _SDK_REFUSALS, VendorRefused, refusal_kind
from ...runtime.scrub import AuthoredRefusal
from .auth import AUTH_EXPIRED_MESSAGE, AuthExpired, raise_if_auth_failure, reply_detail

_log = logging.getLogger('orchestrator.agent_sdk')


class ModelRefused(VendorRefused, AuthoredRefusal):
    """The API refused a turn the Claude CLI ran. A `VendorRefused`, as the providers path
    raises for the same refusal; an `AuthoredRefusal`, so setup and chat show the sentence."""


#: The CLI's own name for the API's error (`AssistantMessage.error`) -> the providers' kind.
_CLI_KINDS = {
    'billing_error': 'billing_error',
    'authentication_failed': 'authentication_error',
    'rate_limit': 'rate_limit_error',
}

MODEL_ERROR = (
    '{p} returned an error instead of an answer, so this step did not finish. Retry; if it '
    'keeps failing, check this project’s {p} connection.'
)


def raise_if_errored(message, cli_error=None, api_key=False) -> None:
    """Raise the named failure a `ResultMessage` flagged `is_error` stands for.

    The CLI does not raise when the API refuses a turn: the refusal ("Credit balance is too
    low") arrives as ordinary assistant text, and only the closing ResultMessage says it was
    an error. Read as an answer, an out-of-credit key asked the person to reply and carry on
    (self-host e2e, 2026-10-03). `cli_error` is the `AssistantMessage.error` seen this turn.

    Only `subtype == 'success'` is an API error: `error_max_turns` is the turn cap, which a
    caller already handles, and `error_during_execution` is what an interrupt ends on.
    `api_key` picks the auth copy: a metered key is re-entered, a subscription re-signed-in.
    The CLI's text reaches the local log only; the raised message is authored copy."""
    if not getattr(message, 'is_error', False) or getattr(message, 'subtype', '') != 'success':
        return
    text = getattr(message, 'result', '') or ''
    kind = refusal_kind(_CLI_KINDS.get(cli_error), getattr(message, 'api_error_status', None), text)
    _log.warning('turn ended in an API error (%s): %s', kind or cli_error, reply_detail(text))
    if kind == 'authentication_error':
        raise AuthExpired(
            _SDK_REFUSALS[kind].format(p='Anthropic') if api_key else AUTH_EXPIRED_MESSAGE
        )
    refused = ModelRefused(
        'anthropic', (_SDK_REFUSALS.get(kind) or MODEL_ERROR).format(p='Anthropic')
    )
    # The CLI's own words ("Prompt is too long") say the turn did not fit, so a caller can
    # summarise and ask again; the authored sentence above no longer carries them.
    refused.overflow = is_overflow(Exception(text))
    raise refused


def usage_tokens(usage):
    """(input_total, output, cache_read) out of one vendor usage blob.

    Prompt caching moves nearly all of a turn's input into the CACHE counters, so
    `input_tokens` alone is not the input: a Plan turn that had just read a 74-line
    file reported `input_tokens: 20` while the real prompt sat in
    `cache_read_input_tokens`. Reading only the one field under-reported both the
    token line the user is shown and the cost derived from it.

    The runner has always read all three (`runtime_claude.parse_usage`), and codex
    already rides `TurnResult.tokens_cached_input` for exactly this
    reason (llm/codex_events.py: "cost ~4-9x on warm turns"). This is the Claude
    chat path catching up — one seam, so the two call sites cannot drift again.

    Accepts BOTH the dict and the attribute shape, because the SDK has used each.
    Returns (None, None, None) for absent usage so a subscription turn that reports
    nothing renders as unknown rather than as a confident zero.
    """
    if usage is None:
        return (None, None, None)
    get = usage.get if isinstance(usage, dict) else (lambda k, d=None: getattr(usage, k, d))
    base, read, write = (
        get('input_tokens'),
        get('cache_read_input_tokens'),
        get('cache_creation_input_tokens'),
    )
    if base is None and read is None and write is None:
        return (None, get('output_tokens'), None)
    return ((base or 0) + (read or 0) + (write or 0), get('output_tokens'), read)


class TurnResult:
    """Outcome of one chat turn. tokens may be None (subscription usage absent).

    `hedged` / `hedge_winner` (T-201) record whether a warm TTFT hedge raced this
    call and which side answered ('primary' | 'hedge'). They default to
    False/None, so every existing construction — the cold path, agentic chat, and
    every test fake that builds a TurnResult positionally — is unchanged.

    `tokens_cached_input` (codex and Claude): cached_input_tokens, a
    SUBSET of tokens_input billed at the cache-read rate. None everywhere the
    vendor doesn't report it — the pricing seam then bills all input at the full
    rate. Appended LAST with a default so positional constructions stay valid.

    `tool_calls` (local usage report): {bare_tool_name: count} tallied over the
    turn's ALLOWED tool calls only (denied/capped calls don't count — they never
    ran). None on a tool-free completion; {} on a tool-capable turn that called
    nothing. Also appended LAST with a default, same reasoning.

    `cost_usd`: the dollar cost the VENDOR reported for this run. None everywhere
    the runtime does not report one — the caller then prices from tokens via
    llm/pricing. Appended LAST with a default so positional constructions stay valid."""

    __slots__ = (
        'text',
        'tokens_input',
        'tokens_output',
        'hedged',
        'hedge_winner',
        'tokens_cached_input',
        'tool_calls',
        'cost_usd',
    )

    def __init__(
        self,
        text: str,
        tokens_input=None,
        tokens_output=None,
        hedged=False,
        hedge_winner=None,
        tokens_cached_input=None,
        tool_calls=None,
        cost_usd=None,
    ):
        self.text = text
        self.tokens_input = tokens_input
        self.tokens_output = tokens_output
        self.hedged = hedged
        self.hedge_winner = hedge_winner
        self.tokens_cached_input = tokens_cached_input
        self.tool_calls = tool_calls
        self.cost_usd = cost_usd


def turn_result(
    pieces, tokens_input, tokens_output, tokens_cached, tool_calls, cost_usd=None, auth_message=None
) -> TurnResult:
    """Assemble the AGENTIC tool loop's outcome from the rounds it collected — or
    refuse to, when those rounds are really the CLI reporting a dead credential.

    THE REFUSAL IS THE POINT, and it belongs here rather than in the loop. The
    bundled CLI does not raise on an expired or invalid token: it completes the turn
    and hands the 401 back AS the assistant text. `run_completion` has sniffed for
    that since 2026-08-21 — but `run_turn` never did, and `run_turn` is what the
    local rulebook scan runs on. So on 2026-09-02 a signed-out scan reported SUCCESS
    and stored one sentence ("Failed to authenticate. API Error: 401 OAuth access
    token is invalid.") as the project's whole rulebook: nothing between this return
    and `_finish_ok` objects to a non-empty string. A failure reported as success.

    WHAT KEEPS A WORKING TURN WORKING is no longer length, and the claim that used to
    stand here — that a real rulebook "can not be mis-read" — was only ever true above
    600 chars. Below it, a terse 323-char rulebook for a JWT library that legitimately
    said `re-authenticate` and `401` was classified as a signed-out session, as was a
    66-char chat answer about a login screen. Two things protect a real answer now:

      • `detect_auth_failure` is ANCHORED — a refusal must be the HEAD of the reply, not
        a phrase somewhere inside it (see sdk_auth's head rule). This is the guard doing
        the work, and it is the shared one, so both drivers get it.
      • TOOL CALLS, checked here because this is the only layer that has them. A dead
        credential makes ZERO tool calls — every 401 in the e2e logs reads
        `0 tool call(s) {}` — so a turn that actually read or grepped something ran on a
        LIVE credential and does not need asking. Note the asymmetry: >0 calls proves
        live, 0 proves nothing (a simple chat answer needs no tools), so this may only
        ever SUPPRESS the raise, never cause one. What it does not cover is a credential
        that dies mid-turn after a successful call; the anchored text rule is what stands
        behind that, on the next turn.

    The join happens BEFORE the sniff on purpose: a 401 arrives as the whole answer,
    while judging the last round alone would put a short, honest closing sentence about
    a 401 page inside the gate.

    The raw reply reaches the local log (token shapes scrubbed by `reply_detail`) and
    never the raised message, which is authored copy — the same split the
    run_completion call site uses.

    `auth_message` is WHOSE copy that is. The three vendor constants all raise the same
    `AuthExpired`, so hard-coding Claude's here told a Codex user to reconnect a Claude
    subscription with nothing type-level able to notice. Each driver hoists it once and
    passes that one local. `cost_usd` rides along so a runtime that reports real dollars
    keeps them: a return that dropped them would trade a wrong byline for a wrong bill."""
    text = '\n\n'.join(pieces)
    if not sum((tool_calls or {}).values()):
        raise_if_auth_failure(text, message=auth_message)
    return TurnResult(
        text,
        tokens_input,
        tokens_output,
        tokens_cached_input=tokens_cached,
        tool_calls=tool_calls,
        cost_usd=cost_usd,
    )
