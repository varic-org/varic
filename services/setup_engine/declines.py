"""Whether an answer said no. Split from `inbox.py` at the 500-line wall.

An ask's decline options are marked when it is made (`declines`), so the answer is judged by
the option the person picked, never by reading its words again (`verdict.unforced`). A typed
answer, or an option nobody marked, falls back to its words.
"""

from __future__ import annotations

import re

#: `AUTO_YES`: a card Auto answered when they switched to it (`Conversation.set_autonomy`).
AUTO_YES = 'yes (Auto)'
_YES = ('yes', 'y', 'allow', 'ok', 'true', 'approve', 'approved', AUTO_YES.lower())

#: `ask_user`'s `decline`: the agent marks its own no-options when it asks.
DECLINE_PROP = {
    'type': 'array',
    'items': {'type': 'string'},
    'description': 'the options that say no ("Leave it"): picking one ends that problem',
}


def _yes(value) -> bool:
    return value is True or str(value).strip().lower() in _YES


#: An option no one marked that says no: "Leave it", "Don't, find another way", "Skip".
_DECLINE_OPTION = re.compile(
    r"\s*(?:no\b|nope\b|none\b|skip\w*|leave it\b|don['’]?t\b|do not\b|never ?mind\b"
    r'|not (?:now|given)\b)',
    re.I,
)
#: A typed answer that says no -- also "stop", "cancel": an option "Stop the old container" is
#: a yes to stopping it, so those two words are read only in what the person typed.
_DECLINE_TEXT = re.compile(rf'{_DECLINE_OPTION.pattern}|\s*(?:stop|cancel|false|leave)\b', re.I)


def declines(options) -> list:
    """The options of an ask that say no, marked when the ask is made: the answer is judged by
    the option picked, never by reading its text again (`verdict.unforced`)."""
    return [str(o) for o in options or () if _DECLINE_OPTION.match(str(o))]


def declined(ask: dict, value) -> bool:
    """The person said no: picked an option marked as one, refused a permission, left it
    empty, or typed a no of their own."""
    v = str(value if value is not None else '').strip()
    if ask['kind'] == 'permission':
        return not _yes(value)
    if ask['kind'] == 'secret':
        return v != 'saved'
    if v in ask.get('options', ()):
        return v in ask.get('declines', ())
    return not v or bool(_DECLINE_TEXT.match(v))
