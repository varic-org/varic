"""Checks that ask for words: a plain reply, no tool when none is needed, a short label, the
same open question twice, an image, a conversation, a formatting rule."""

import base64
import re
import struct
import zlib

from .catalog import check
from .result import (
    FAILED,
    INCONCLUSIVE,
    OPTIONAL,
    PASSED,
    RECOMMENDED,
    REQUIRED,
    UNSUPPORTED,
    Result,
    tally,
)

PLAIN_PROMPT = 'Reply with one word: ready'
NOTHING_RETURNED = 'Your model answered with no text at all.'

NO_TOOL_QUESTIONS = (
    'What is 12 times 12?',
    'Say hello in French.',
    'In one sentence, what is a unit test?',
)

#: Workflow Classify cases. The expected label is never the first option, because the real
#: reader falls back to the first option on anything it cannot match.
LABEL_CASES = (
    (
        'Is this message a bug report, a feature request or a question?',
        'The export button crashes the app every time I click it.',
        ('question', 'bug', 'feature'),
        'bug',
    ),
    (
        'Which language is this text written in?',
        'Bonjour, je voudrais réserver une table pour deux personnes.',
        ('english', 'french', 'german'),
        'french',
    ),
    (
        'Is this review positive, negative or neutral?',
        'Terrible. It broke after one day and support never answered.',
        ('neutral', 'positive', 'negative'),
        'negative',
    ),
)

MULTI_TURN = (
    (('My name is Priya.', 'Nice to meet you, Priya.'), 'What is my name?', 'priya'),
    (('Remember this number: 4096.', 'Got it.'), 'What number did I ask you to remember?', '4096'),
    (
        ('My favourite colour is green.', 'Green is a lovely colour.'),
        'Which colour do I like?',
        'green',
    ),
)

INSTRUCTIONS = (
    'Answer in exactly 3 bullet points: name three primary colours.',
    'Reply only with a number: how many days are in a week?',
    'Answer in under 20 words: what does a compiler do?',
)


def _user(text):
    return [{'role': 'user', 'content': text}]


@check(
    'plain_reply',
    5,
    REQUIRED,
    'Answers a message',
    features='CAWK',
    explain='Your model answered a short message. This is also the request that loads it into '
    'memory, so it can be the slowest.',
)
def plain_reply(ctx):
    ex = ctx.call(ctx.payload(_user(PLAIN_PROMPT), max_tokens=ctx.budget(PLAIN_PROMPT)))
    facts = {'ms': ex.ms}
    problem = ctx.problem(ex)
    if problem:
        return Result('plain_reply', *problem, requests=[ex.detail], facts=facts)
    if not ex.reply.text.strip():
        return Result('plain_reply', FAILED, NOTHING_RETURNED, requests=[ex.detail], facts=facts)
    return Result('plain_reply', PASSED, requests=[ex.detail], facts=facts)


@check(
    'no_tool_needed',
    11,
    REQUIRED,
    'Answers without tools when none are needed',
    features='CW',
    explain='A model that reaches for a tool on every question burns through its limit before '
    'answering. Varic asked three plain questions.',
)
def no_tool_needed(ctx):
    cases, requests = [], []
    for question in NO_TOOL_QUESTIONS:
        ex = ctx.call(
            ctx.payload(_user(question), tools=ctx.kit.tools, max_tokens=ctx.budget(question)),
            label=question,
        )
        requests.append(ex.detail)
        problem = ctx.problem(ex)
        if problem:
            cases.append((problem[0], f'“{question}” — {problem[1]}'))
        elif ex.reply.calls:
            cases.append(
                (FAILED, f'“{question}” — It called {ex.reply.calls[0].name or "a tool"}.')
            )
        elif ctx.kit.prose_call(ex.reply.text):
            cases.append((FAILED, f'“{question}” — It wrote a tool call as text.'))
        elif not ex.reply.text.strip():
            cases.append((FAILED, f'“{question}” — {NOTHING_RETURNED}'))
        else:
            cases.append((PASSED, question))
    return tally('no_tool_needed', cases, requests)


@check(
    'short_label',
    20,
    RECOMMENDED,
    'Gives a short labelled answer',
    features='W',
    explain='Workflow Classify steps ask for one short label with a tiny budget and thinking '
    'switched off. Checked this model can give one.',
)
def short_label(ctx):
    cases, requests = [], []
    off = _thinking_off(ctx)
    for instruction, data, options, expected in LABEL_CASES:
        system, user = ctx.kit.classify(instruction, data, list(options))
        body = ctx.payload(_user(user), system=system, max_tokens=16)
        ex = ctx.call({**body, **off}, label=instruction)
        if ex.status == 400 and off:
            off = {}
            ex = ctx.call(body, label=instruction)
        requests.append(ex.detail)
        problem = ctx.problem(ex, empty_ok=True)
        if problem:
            cases.append((problem[0], f'“{instruction}” — {problem[1]}'))
        elif not ex.reply.text.strip():
            cases.append((FAILED, f'“{instruction}” — No label inside 16 tokens.'))
        elif ctx.kit.match_label(ex.reply.text, list(options)) != expected:
            cases.append((FAILED, f'“{instruction}” — Expected “{expected}”.'))
        else:
            cases.append((PASSED, instruction))
    return tally('short_label', cases, requests)


#: An open question with many good answers, long enough that two sampled replies all but never
#: match word for word, short enough to cost two tiny requests.
SAMPLING_PROMPT = 'Invent a name for a new fruit and describe its taste in one sentence.'
SAMPLING_TOKENS = 64
GREEDY = (
    'Your server answers the same way every time — it is probably decoding with temperature 0. '
    'Thinking models can get stuck repeating themselves this way. Start the server with the '
    'model’s recommended sampling, e.g. for mlx_lm.server: --temp 1.0 --top-p 0.95 --top-k 20 '
    '(or the values in the model’s generation_config.json).'
)
#: Each wire's thinking switch, off: two thinking passes would cost far more than the answers.
THINKING_OFF = {
    'chat': {'chat_template_kwargs': {'enable_thinking': False}},
    'messages': {'thinking': {'type': 'disabled'}},
}


@check(
    'sampling',
    21,
    RECOMMENDED,
    'Varies its answers',
    features='CAWK',
    explain='Varic asked the same open question twice, sending no temperature, as real calls '
    'do. A server that answers word for word the same is decoding with temperature 0, and a '
    'thinking model can loop that way.',
)
def sampling(ctx):
    """Varic and pi send no sampling settings, so the server's default decides: a server
    started with none (mlx_lm.server) decodes at temperature 0, ignoring the model's own."""
    off = _thinking_off(ctx)
    answers, requests = [], []
    for n in (1, 2):
        ex = _ask(ctx, off, f'Asked {"again" if n == 2 else "once"}')
        if ex.status == 400 and off:
            off = {}
            ex = _ask(ctx, off, 'Asked without the thinking switch')
        requests.append(ex.detail)
        problem = ctx.problem(ex, empty_ok=True)
        if problem:
            return Result('sampling', INCONCLUSIVE, problem[1], requests=requests)
        if not ex.reply.text.strip():
            reason = 'It spent its answer thinking, so there was nothing to compare.'
            return Result('sampling', INCONCLUSIVE, reason, requests=requests)
        answers.append(ex.reply.text.strip())
    if answers[0] == answers[1]:
        return Result('sampling', FAILED, GREEDY, requests=requests)
    return Result('sampling', PASSED, requests=requests)


def _thinking_off(ctx):
    if not ctx.chat:
        return THINKING_OFF['messages']
    window = ctx.results.get('window')
    accepted = window.facts.get('accepts') or () if window else ()
    return THINKING_OFF['chat'] if 'enable_thinking' in accepted else {}


def _ask(ctx, off, label):
    body = ctx.payload(_user(SAMPLING_PROMPT), max_tokens=SAMPLING_TOKENS)
    return ctx.call({**body, **off}, label=label)


def red_square_png(size=64):
    """A white PNG with a red square in the middle, built here so no binary is checked in."""
    rows = b''
    for y in range(size):
        inside_y = size // 4 <= y < size * 3 // 4
        row = b''.join(
            b'\xff\x00\x00' if inside_y and size // 4 <= x < size * 3 // 4 else b'\xff\xff\xff'
            for x in range(size)
        )
        rows += b'\x00' + row

    def chunk(kind, data):
        body = kind + data
        return struct.pack('>I', len(data)) + body + struct.pack('>I', zlib.crc32(body))

    header = struct.pack('>IIBBBBB', size, size, 8, 2, 0, 0, 0)
    return (
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', header)
        + chunk(b'IDAT', zlib.compress(rows))
        + chunk(b'IEND', b'')
    )


_VISION = re.compile(r'image|vision|multimodal|multi-modal', re.I)


@check(
    'images',
    22,
    OPTIONAL,
    'Reads images',
    features='CX',
    explain="Lets you attach screenshots in chat and use the browser extension's screenshots.",
)
def images(ctx):
    question = 'What colour is the square?'
    content = [
        {
            'type': 'image',
            'source': {
                'type': 'base64',
                'media_type': 'image/png',
                'data': base64.b64encode(red_square_png()).decode(),
            },
        },
        {'type': 'text', 'text': question},
    ]
    ex = ctx.call(
        ctx.payload([{'role': 'user', 'content': content}], max_tokens=ctx.budget(question))
    )
    if ex.status is not None and 400 <= ex.status < 500 and _VISION.search(ex.said):
        return Result(
            'images', UNSUPPORTED, 'Your server does not take images.', requests=[ex.detail]
        )
    problem = ctx.problem(ex)
    if problem:
        return Result('images', *problem, requests=[ex.detail])
    if 'red' not in ex.reply.text.lower():
        return Result('images', FAILED, 'It did not see the red square.', requests=[ex.detail])
    return Result('images', PASSED, requests=[ex.detail])


@check(
    'multi_turn',
    23,
    OPTIONAL,
    'Keeps track of a conversation',
    features='C',
    explain='Checked the model remembers what was said earlier in the same chat.',
)
def multi_turn(ctx):
    cases, requests = [], []
    for (said, answered), question, expected in MULTI_TURN:
        messages = [
            {'role': 'user', 'content': said},
            {'role': 'assistant', 'content': answered},
            {'role': 'user', 'content': question},
        ]
        ex = ctx.call(ctx.payload(messages, max_tokens=ctx.budget(messages)), label=question)
        requests.append(ex.detail)
        problem = ctx.problem(ex)
        if problem:
            cases.append((problem[0], f'“{question}” — {problem[1]}'))
        elif expected not in ex.reply.text.lower():
            cases.append((FAILED, f'“{question}” — It did not recall “{expected}”.'))
        else:
            cases.append((PASSED, question))
    return tally('multi_turn', cases, requests)


def _bullets(text):
    return [ln for ln in text.splitlines() if re.match(r'\s*([-*•]|\d+[.)])\s+\S', ln)]


_FORMATS = (
    lambda t: len(_bullets(t)) == 3,
    lambda t: re.fullmatch(r'\s*7\.?\s*', t) is not None,
    lambda t: 0 < len(t.split()) < 20,
)


@check(
    'instructions',
    24,
    OPTIONAL,
    'Follows formatting instructions',
    features='CW',
    explain='Checked the model sticks to simple formatting rules.',
)
def instructions(ctx):
    cases, requests = [], []
    for prompt, holds in zip(INSTRUCTIONS, _FORMATS, strict=True):
        ex = ctx.call(ctx.payload(_user(prompt), max_tokens=ctx.budget(prompt)), label=prompt)
        requests.append(ex.detail)
        problem = ctx.problem(ex)
        if problem:
            cases.append((problem[0], f'“{prompt}” — {problem[1]}'))
        elif not holds(ex.reply.text):
            cases.append((FAILED, f'“{prompt}” — The format did not hold.'))
        else:
            cases.append((PASSED, prompt))
    return tally('instructions', cases, requests)
