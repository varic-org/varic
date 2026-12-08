"""One model turn, let go the moment Stop is pressed. Split from `shell.py` at the 500-line
wall: it is about the turn, not the shell, and `shell` re-exports it under its old address."""

from __future__ import annotations

import threading


class _LetGo:
    """A model turn abandoned because the person pressed Stop: no text, so no block."""

    text = ''


def until_cancelled(cancel, call):
    """Run one model turn, but return the moment `cancel` is set instead of waiting it out.

    A stopped run used to sit through the rest of the turn -- the model reading "shell tools
    are withdrawn" and then writing a whole runbook -- for a minute after Stop. The abandoned
    turn finishes on its own daemon thread (every tool it reaches is withdrawn) and nothing
    reads what it says.
    """
    if cancel is None:
        return call()
    box: dict = {}

    def work():
        try:
            box['out'] = call()
        except BaseException as exc:  # noqa: BLE001 -- re-raised on the caller's thread
            box['err'] = exc

    t = threading.Thread(target=work, daemon=True, name='setup-turn')
    t.start()
    while t.is_alive():
        if cancel.wait(0.5):
            return _LetGo()
        t.join(0.5)
    if 'err' in box:
        raise box['err']
    return box['out']
