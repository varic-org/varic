"""A model that is stuck: the same text over and over, raw control tokens, or the prompt's
placeholder handed back as the answer. Read off the text alone, so it holds for any model.

Seen on a real run (Qwen3.6-35B on the user's MLX server, three tickets in parallel): every
answer degenerated into `.\\n\\n` x 8000, a 270-character paragraph x 240, or
`<|mask_start|>thinking\\n</think>\\n\\n` x 1600, each for nine minutes until the server's
length cap. Nothing here waits that long.

LEGIT REPETITION IS NOT A LOOP. Code repeats: a lockfile, a long JSON array, a table. An
exact repeat is required (a lockfile's entries differ), and the span it must cover grows with
how plausible the unit is in real code: punctuation and whitespace alone (never thousands of
characters of real output) stop sooner than a unit with letters or digits in it.
"""

import json
import re

TAIL = 16384
CHECK_EVERY = 128
KEY = 32
MAX_PERIOD = 600
# Exact-repeat span before a unit counts as a loop.
SPAN_BARE = 800  # no letter or digit in the unit: `.\n\n`, `----`, blank lines
SPAN_SHORT = 6000  # a short unit with letters or digits: `0, ` in a zeros array
SPAN_LONG = 3000  # a unit of 40+ characters: a whole line or paragraph, again and again
LONG_UNIT = 40
REPEATS_LONG = 8
# Control tokens a server should never send as text.
_MARKER = re.compile(r'<\|[A-Za-z0-9_]{1,40}\|>|</?think>')
MARKER_WINDOW = 2000
MARKERS = 8
_PLACEHOLDER = re.compile(r'<[a-z][a-z _-]{0,30}>')
_MARKER_BLOCK = re.compile(r'<<<RESULT>>>\s*(\{.*?\})\s*<<<END>>>', re.DOTALL)
_FIX = (
    'This is usually the server rather than the ticket: the model’s chat template or '
    'context window is set wrong for it, or the model is too small for coding work. Check '
    'the model on your server, or pick another one.'
)


def _shown(unit: str) -> str:
    cut = unit.find('\n') + 1  # start the quote where a line does
    text = (unit[cut:] + unit[:cut]).strip() or unit
    return json.dumps(text[:40], ensure_ascii=False)[1:-1]


def loop(text: str) -> str:
    """The repeated unit when `text` ends in a loop, else ''."""
    if len(text) < KEY * 2:
        return ''
    key = text[-KEY:]
    prior = text.rfind(key, 0, len(text) - 1)
    if prior < 0:
        return ''
    period = len(text) - KEY - prior
    if period > MAX_PERIOD:
        return ''
    unit = text[-period:]
    if not any(c.isalnum() for c in unit):
        need = SPAN_BARE
    elif period >= LONG_UNIT:
        need = max(SPAN_LONG, period * REPEATS_LONG)
    else:
        need = SPAN_SHORT
    if len(text) < need + period or text[-need:] != text[-need - period : -period]:
        return ''
    return unit


def stuck(text: str) -> str:
    """Why `text` is a stuck model, in words a ticket can show, else ''."""
    found = _MARKER.findall(text[-MARKER_WINDOW:])
    if len(found) >= MARKERS:
        return (
            'Your model got stuck: its output turned into raw control tokens '
            f'({", ".join(f"“{m}”" for m in dict.fromkeys(found))} again and again), so the '
            f'run was stopped. {_FIX}'
        )
    unit = loop(text)
    if unit:
        return (
            f'Your model got stuck repeating itself (“{_shown(unit)}” over and over), so '
            f'the run was stopped. {_FIX}'
        )
    return ''


def placeholder(text: str) -> str:
    """The prompt's placeholder when it is all the answer says: the whole reply, or the notes
    of its last result block (`<reason>`, `<short>`). '' otherwise."""
    reply = (text or '').strip()
    if _PLACEHOLDER.fullmatch(reply):
        return reply
    blocks = _MARKER_BLOCK.findall(reply)
    if not blocks:
        return ''
    try:
        notes = json.loads(blocks[-1]).get('notes')
    except (ValueError, AttributeError):
        return ''
    return notes if isinstance(notes, str) and _PLACEHOLDER.fullmatch(notes.strip()) else ''


def is_template(payload) -> bool:
    """A result block whose notes are still the prompt's placeholder: never an answer."""
    notes = (payload or {}).get('notes') if isinstance(payload, dict) else None
    return isinstance(notes, str) and bool(_PLACEHOLDER.fullmatch(notes.strip()))


def answer_failure(text: str) -> str:
    """Why a finished answer is not one: stuck, or only the placeholder. '' when it is."""
    held = placeholder(text)
    if held:
        return (
            f'Your model answered with the prompt’s placeholder “{held}” instead of doing '
            f'the work, so nothing was changed. {_FIX}'
        )
    return stuck(text or '')


class Watch:
    """`supervise.stream`'s watch for a stuck model. `delta(line)` is the adapter's: the text
    one stream line adds, '' for none, None for a line that starts a new message."""

    def __init__(self, delta):
        self._delta = delta
        self._text = ''
        self._fresh = 0
        self._said = ''

    def feed(self, line, now: float) -> None:  # noqa: ARG002 -- the seam's signature
        if self._said:
            return
        piece = self._delta(line)
        if piece is None:
            self._text, self._fresh = '', 0
            return
        if not piece:
            return
        self._text = (self._text + piece)[-TAIL:]
        self._fresh += len(piece)
        if self._fresh >= CHECK_EVERY:
            self._fresh = 0
            self._said = stuck(self._text)

    def verdict(self, now: float):  # noqa: ARG002
        return self._said or None
