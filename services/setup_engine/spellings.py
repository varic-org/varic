"""One ask per command, however the agent re-spells it. Split from `inbox.py` at the 500-line wall.

A kind of action (`containers`, `install:jq`) is one card for every spelling (`grants`). Inline
code is not: `manage.py shell -c "<code>"` is keyed by its EXACT text, because the code is a
string varic cannot read and a yes to one string is no yes to another. Run 4 (2026-12-10) showed
what that left open: a card still unanswered, the agent re-wrote the code and got a second card,
then a third -- five cards for one account -- and a late yes was announced as covering "every
spelling", which for exact text it never did.

`shape` is the command with each argument that holds words (the code) masked. It never grants:
it only (1) sends a re-spelling to the card already open instead of a new one, and (2) carries a
no to every re-spelling. A yes stays the exact text, said so, run byte for byte.
"""

from __future__ import annotations

import re

_CODE = re.compile(r'\s')
MASK = '<code>'


def shape(argv) -> str:
    """The command with every argument that holds whitespace -- a program in a string -- masked."""
    tokens = [str(a) for a in argv or ()]
    return ' '.join(MASK if _CODE.search(t) else t for t in tokens)


#: A shell script is any number of commands: two scripts are two actions, never one re-written.
_SHELLS = frozenset('sh bash zsh dash ksh fish'.split())


def masked(argv) -> bool:
    """Code handed to an interpreter (python, node, `manage.py shell -c`), never to a shell."""
    tokens = [str(a) for a in argv or ()]
    return MASK in shape(tokens) and not any(t.rsplit('/', 1)[-1] in _SHELLS for t in tokens)


def exact(ask: dict) -> bool:
    """The card's yes covers its exact text only (`grants.always_asks` keys it by text)."""
    return (ask.get('key') or ask.get('name')) == ask.get('name')


def late(ask: dict, yes: bool) -> str:
    """What the agent hears when a permission card is answered after its tool call let go."""
    if yes and exact(ask):
        return (
            f'The answer to `{ask["name"]}` was yes -- for that EXACT command only: it runs code '
            'varic cannot read, so another spelling is another question. Run it again byte for '
            'byte, where it belongs in the setup.'
        )
    if yes:
        return (
            f'The answer to `{ask["name"]}` was yes, and it covers every spelling of that '
            'action for the rest of this run: run it where it belongs in the setup, and do '
            'not ask about it again.'
        )
    return (
        f'The answer to `{ask["name"]}` was no, and a no is final: do not ask for it again '
        'in any form -- not re-worded, not as other code through the same command. Do without it.'
    )


def waiting(text: str) -> str:
    """The tool result for a re-spelling while the first spelling's card is still open."""
    return (
        f'Not asked again: a card about `{text}` is still open, and this is the same command '
        're-written. Do not re-write it again. Do what does not need it, or end your turn; if '
        'the answer is yes, run that command exactly as it was asked.'
    )


def held(reason: str, exact_text: str = '') -> str:
    """The tool result when the card is put up and still has no answer."""
    if exact_text:
        return (
            f'varic asked about this and has no answer yet: {reason}. The card is for this '
            'exact command: do not re-write it while it is open. Do what does not need it, or '
            'end your turn -- the answer arrives as your next message; on a yes, run it '
            'byte for byte.'
        )
    return (
        f'varic asked about this and has no answer yet: {reason}. That question '
        'covers every spelling of this action: do not retry it under another name '
        '(docker / docker-compose / docker compose are one). Do what does not need '
        'it, or end your turn -- their answer arrives as your next message.'
    )


def on_hold(inbox, argv, reason: str) -> str:
    """The tool result for a command whose answer is not in: a re-spelling of an open card is
    pointed at it; a new exact-text card says so; a kind's card covers every spelling."""
    first = inbox.open_like(argv) if inbox is not None and masked(argv) else ''
    if first:
        return waiting(first)
    text = ' '.join(argv)
    exact_text = text if inbox is not None and text in {a['name'] for a in inbox.pending()
                                                        if exact(a)} else ''  # fmt: skip
    return held(reason, exact_text)
