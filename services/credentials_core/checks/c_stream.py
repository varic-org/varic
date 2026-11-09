"""Checks about time: a streamed reply, a stop that stops, speed, two requests at once."""

import contextvars
import time
from concurrent.futures import ThreadPoolExecutor

from llm_core import budget as _budget

from .c_reply import PLAIN_PROMPT
from .catalog import check
from .context import Stopped
from .result import (
    FAILED,
    INCONCLUSIVE,
    NEEDS_STREAMING,
    PASSED,
    RECOMMENDED,
    UNSUPPORTED,
    Result,
)

#: Several words, so a streaming server has more than one piece to send.
STREAM_PROMPT = 'Count from 1 to 10, separated by spaces.'
LONG_COUNT = 'Count from 1 to 500, one number per line.'
LONG_COUNT_TOKENS = 1500
FIRST_WORD_S = 10
#: Less than this between the first and the last piece is a reply that arrived all at once.
MIN_SPREAD_MS = 150
UNMEASURED = "Couldn't measure speed — the reply arrived all at once, so there was nothing to time."

MIN_RATE = 10


def _user(text):
    return [{'role': 'user', 'content': text}]


def rate(reply, ms, first_ms):
    """Tokens a second after the first word, from the server's count or, failing that, the
    text it wrote."""
    if reply is None or first_ms is None:
        return None
    if ms - first_ms < MIN_SPREAD_MS:
        # It all arrived at once (a buffering proxy): there is no stream to time (H4).
        return None
    tokens = reply.out_tokens or _budget.estimate(reply.text)
    return round(tokens / ((ms - first_ms) / 1000)) if tokens else None


@check(
    'streaming',
    13,
    RECOMMENDED,
    'Streams replies',
    features='AC',
    explain='Replies arrive word by word, so you see progress and Stop works. Agents rely on it.',
)
def streaming(ctx):
    ex = ctx.stream(
        ctx.payload(_user(STREAM_PROMPT), max_tokens=ctx.budget(STREAM_PROMPT), stream=True)
    )
    out = lambda status, reason='', facts=None: Result(
        'streaming', status, reason, requests=[ex.detail], facts=facts or {}
    )
    if ex.status == 400 and 'stream' in ex.said.lower():
        return out(UNSUPPORTED, 'Your server does not stream replies.')
    problem = ctx.problem(ex)
    if problem:
        return out(*problem)
    if ex.content_events < 2:
        return out(FAILED, 'It sent the whole answer in one piece.')
    if not ex.ended:
        return out(FAILED, 'The stream broke off before it finished.')
    return out(
        PASSED,
        facts={
            'first_ms': ex.first_ms,
            'rate': rate(ex.reply, ex.ms, ex.first_ms),
            'buffered': ex.first_ms is not None and ex.ms - ex.first_ms < MIN_SPREAD_MS,
        },
    )


@check(
    'stop',
    14,
    RECOMMENDED,
    'Stops when asked',
    requires=('wire', 'streaming'),
    skip_reason=NEEDS_STREAMING,
    features='CA',
    explain='When you press Stop, your server should stop working on the answer, not finish it '
    'in the background.',
)
def stop(ctx):
    speed = ctx.results['streaming'].facts.get('rate')
    first = ctx.stream(
        ctx.payload(_user(LONG_COUNT), max_tokens=LONG_COUNT_TOKENS, stream=True),
        stop_after=3,
        label='Started, then hung up after the first words',
    )
    follow = ctx.call(
        ctx.payload(_user(PLAIN_PROMPT), max_tokens=ctx.budget(PLAIN_PROMPT)),
        label='Asked again at once',
    )
    requests = [first.detail, follow.detail]
    problem = ctx.problem(follow)
    if problem:
        return Result('stop', *problem, requests=requests)
    if not speed:
        return Result(
            'stop', INCONCLUSIVE, 'There was no speed to compare against.', requests=requests
        )
    would_take = LONG_COUNT_TOKENS / speed
    if follow.ms / 1000 >= would_take / 2:
        reason = (
            f'Your server kept working on the stopped answer: the next one waited '
            f'{follow.ms / 1000:.1f} s.'
        )
        return Result('stop', FAILED, reason, requests=requests)
    return Result('stop', PASSED, requests=requests)


@check(
    'speed',
    17,
    RECOMMENDED,
    'Fast enough',
    features='CAWKX',
    explain='First word after {first} s, then about {rate} tokens a second. Slow models make chat '
    'and agents feel stuck.',
    about='Checks the first word comes within 10 seconds and the rest at 10 tokens a second or '
    'more. Slow models make chat and agents feel stuck.',
)
def speed(ctx):
    streamed = ctx.results.get('streaming')
    facts = streamed.facts if streamed else {}
    first_ms, tokens_s = facts.get('first_ms'), facts.get('rate')
    if facts.get('buffered'):
        return Result('speed', INCONCLUSIVE, UNMEASURED)
    if first_ms is None or not tokens_s:
        return Result('speed', INCONCLUSIVE, 'There was no streamed reply to time.')
    shown = {'first': round(first_ms / 1000, 1), 'rate': tokens_s}
    if first_ms / 1000 > FIRST_WORD_S or tokens_s < MIN_RATE:
        reason = f'First word after {shown["first"]} s, then about {tokens_s} tokens a second.'
        return Result('speed', FAILED, reason, facts=shown)
    return Result('speed', PASSED, facts=shown)


@check(
    'parallel_requests',
    18,
    RECOMMENDED,
    'Handles two requests at once',
    features='CAW',
    explain='Varic can run a chat and an agent together. Checked your server answers two '
    'requests at once.',
)
def parallel_requests(ctx):
    body = ctx.payload(_user(PLAIN_PROMPT), max_tokens=ctx.budget(PLAIN_PROMPT))
    if ctx.cancelled():
        raise Stopped()
    start = time.monotonic()
    with ThreadPoolExecutor(2) as pool:
        # Each thread inherits the run's pin: `bounded`'s ContextVar rides the copied context.
        futures = [
            pool.submit(
                contextvars.copy_context().run, ctx.call, body, label=f'Request {n}', watch=False
            )
            for n in (1, 2)
        ]
        both = [f.result() for f in futures]
    wall = (time.monotonic() - start) * 1000
    requests = [ex.detail for ex in both]
    for ex in both:
        problem = ctx.problem(ex)
        if problem:
            return Result('parallel_requests', *problem, requests=requests)
        if not ex.reply.text.strip():
            return Result(
                'parallel_requests', FAILED, 'One of them came back empty.', requests=requests
            )
    single = min(ex.ms for ex in both) or 1
    note = 'Runs one at a time.' if wall >= 1.8 * single else ''
    return Result('parallel_requests', PASSED, note=note, requests=requests)
