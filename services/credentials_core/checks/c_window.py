"""Checks about room: the served window against what Varic needs, a long conversation read
whole, and whether a thinking model leaves room to answer."""

import math

from llm_core import budget as _budget

from .. import compat
from .catalog import check
from .result import FAILED, INCONCLUSIVE, PASSED, RECOMMENDED, REQUIRED, Result

TOO_SMALL = (
    'Your server gives this model {window:,} tokens of room. Varic needs about {need:,} for its '
    'instructions, tools and an answer.'
)
UNSAID = 'Your server does not say how much room it gives this model.'

VAULT = 'The vault code is 58213.'
LONG_QUESTION = 'What is the vault code I told you at the very start? Reply with the number.'
LONG_DEFAULT = 16_000
LONG_MAX = 32_000


def needs_about(min_window):
    """The window rule as a person reads it: a round thousand, never less than the rule."""
    return math.ceil(min_window / 1000) * 1000


@check(
    'window',
    6,
    REQUIRED,
    'Enough room to work',
    features='CAWK',
    explain='Your server gives this model {window} tokens of room. Varic needs about '
    '{min_window} for its instructions, tools and an answer.',
    about='Checks the room your server gives this model is enough for Varic’s instructions, '
    'tools and an answer (about 10,000 tokens today).',
)
def window(ctx):
    # Ordered after `plain_reply`: Ollama's `/api/ps` lists only LOADED models, and that request is
    # what loaded it.
    served, source, accepts = ctx.watched(
        lambda: compat._window(ctx.base_url, ctx.read_headers, ctx.model, ctx.until, ctx.listing)
    )
    if ctx.chat:
        until = ctx.slice_until()
        accepts = sorted(
            set(accepts)
            | ctx.watched(
                lambda: compat._thinking_controls(ctx.base_url, ctx.headers, ctx.model, until)
            )
        )
    ctx.window = served
    facts = {'window': served, 'window_source': source, 'accepts': accepts}
    detail = {
        'label': '',
        'sent': 'GET the routes servers publish their loaded context on '
        '(/api/v0/models, /props, /v1/models, /api/ps)',
        'got': f'{served:,} tokens (from {source})' if served else 'None of them named it.',
        'status': None,
        'ms': None,
        'first_ms': None,
    }
    need = needs_about(ctx.kit.min_window)
    if served is None:
        return Result('window', INCONCLUSIVE, UNSAID, requests=[detail], facts=facts)
    if served < ctx.kit.min_window:
        reason = TOO_SMALL.format(window=served, need=need)
        return Result('window', FAILED, reason, requests=[detail], facts=facts)
    return Result('window', PASSED, requests=[detail], facts=facts)


def filler(tokens):
    line = 'Line {}: the weather report says the skies are clear and the winds are light.\n'
    out, chars, i = [], 0, 0
    while chars < tokens * _budget.CHARS_PER_TOKEN:
        i += 1
        out.append(line.format(i))
        chars += len(out[-1])
    return ''.join(out)


@check(
    'long_context',
    15,
    RECOMMENDED,
    'Reads a long conversation',
    features='CAK',
    explain='Varic sent a long message with a detail at the very start. Some servers quietly cut '
    'the start off; this checks yours does not.',
)
def long_context(ctx):
    size = min(LONG_MAX, int(ctx.window * 0.75)) if ctx.window else LONG_DEFAULT
    prompt = f'{VAULT}\n\n{filler(size)}\n{LONG_QUESTION}'
    estimate = _budget.estimate(prompt)
    ex = ctx.call(ctx.payload([{'role': 'user', 'content': prompt}], max_tokens=ctx.budget(prompt)))
    problem = ctx.problem(ex)
    if problem:
        return Result('long_context', *problem, requests=[ex.detail])
    counted = ex.reply.in_tokens
    if (
        counted is not None
        and estimate >= _budget.SUSPICION_MIN_EST
        and counted < _budget.SUSPICIOUS_BELOW * estimate
    ):
        reason = (
            f'Your server counted {counted:,} tokens of a message of about {estimate:,}: it cut '
            'the start off.'
        )
        return Result('long_context', FAILED, reason, requests=[ex.detail])
    if '58213' not in ex.reply.text:
        return Result(
            'long_context',
            FAILED,
            'It did not find the detail at the start.',
            requests=[ex.detail],
        )
    return Result('long_context', PASSED, requests=[ex.detail])


@check(
    'thinking_fit',
    16,
    RECOMMENDED,
    'Leaves room to answer',
    features='CWK',
    explain='Some models think at length before answering. Varic checked this one finishes a '
    'simple answer within the room it has.',
)
def thinking_fit(ctx):
    """`compat._needs`'s question, asked through the run so it leaves evidence: a fixed
    simple question at `min(room, NEEDS_PROBE_TOKENS)`."""
    question = compat.NEEDS_QUESTION
    cap = _budget.NEEDS_PROBE_TOKENS
    if ctx.window is not None:
        room, refusal = _budget.budget_for(ctx.window, _budget.estimate(question) + 32)
        if refusal:
            return Result(
                'thinking_fit',
                FAILED,
                'There is no room left even for the question.',
                facts={'needs': compat.EXCEEDED},
            )
        cap = min(cap, room)
    ex = ctx.call(ctx.payload([{'role': 'user', 'content': question}], max_tokens=cap))
    if ex.error == 'timeout':
        facts = {'needs': compat.SLOW}
        return Result(
            'thinking_fit',
            INCONCLUSIVE,
            'It did not finish in time.',
            requests=[ex.detail],
            facts=facts,
        )
    if ex.status and ex.status != 200 and ctx.window is None:
        named = compat._CEILING_IN_A_REFUSAL.search(ex.said)
        if named:
            ctx.window = int(named.group(1))
    if ex.reply is not None and ex.reply.exhausted:
        return Result(
            'thinking_fit',
            FAILED,
            'It spent its whole budget before it finished a simple answer.',
            requests=[ex.detail],
            facts={'needs': compat.EXCEEDED, 'thinks': ex.reply.thought},
        )
    problem = ctx.problem(ex)
    if problem or not ex.reply.text.strip():
        status, reason = problem or (FAILED, 'It answered with nothing.')
        return Result('thinking_fit', status, reason, requests=[ex.detail])
    count = ex.reply.out_tokens
    verdict = _budget.fit(ctx.window, compat.FITS, count)
    facts = {'needs': compat.FITS, 'needs_tokens': count, 'verdict': verdict,
             'thinks': ex.reply.thought}  # fmt: skip
    if verdict == _budget.FIT_TIGHT:
        reason = (
            f'Your server gives this model {ctx.window:,} tokens of room; after a simple answer '
            f'of about {count:,} tokens there is not enough left for a full one. Raise its '
            'context setting.'
        )
        return Result('thinking_fit', FAILED, reason, requests=[ex.detail], facts=facts)
    return Result('thinking_fit', PASSED, requests=[ex.detail], facts=facts)
