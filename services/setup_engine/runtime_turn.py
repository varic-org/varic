"""The runtime pre-step as a `Conversation` sees it: run it, ask through the inbox, record it.

Kept out of `conversation.py` (near the 500-line wall). Three things: `open_` runs
`runtime_prep.prepare` before the machine exists, so the cage can be started with the store
mounted; `blocked` is the outcome of a named stop, ended before any model call; `stamp`
writes `runtimes` and the runbook's `## Runtimes` section into an outcome, from Varic's own
record and never the model's words.
"""

from __future__ import annotations

import dataclasses
import os
import re
import time

from setup_core import runtimes
from setup_engine import deploy_turn, runtime_prep


def open_(conv):
    """Prepared, or None while the laptop's question is unanswered; raises RuntimeStop."""
    cfg, chosen = conv.runtimes, getattr(conv, 'chosen', None)
    if cfg is None:
        return runtime_prep.Prepared()
    if chosen is not None:  # the repository's own image: its own store, filled in that image
        cfg = dataclasses.replace(cfg, image=chosen.image, user=chosen.user, store_key=chosen.store)
    # No store, or no mise staged (a dev run, an old box): detection and a facts block only. A
    # musl image (alpine) runs no store build: what it lacks is said, not installed.
    ready = cfg.root and cfg.mise_bin and os.path.isfile(cfg.mise_bin)
    ready = ready and (chosen is None or chosen.glibc)
    installer = runtime_prep.native_or_cage(cfg, emit=conv._emit) if ready else None
    conv.inbox.root = conv._ws.path

    def emit(ev):
        # The batch install is what the run is doing before any shell opens (`live.snapshot`).
        if ev.get('event') in ('step_started', 'step_finished'):
            conv.installing = (ev.get('id') or '') if ev['event'] == 'step_started' else ''
            conv.installing_at = time.monotonic()
        conv._emit(ev)

    return runtime_prep.prepare(
        conv._ws.path,
        installer=installer,
        consent=_asker(conv) if cfg.plane == 'native' else None,
        emit=emit,
        prior=conv.prior_runtimes,
        deploy=conv.deploy,
        provided=chosen.provided if chosen is not None else frozenset(),
        unavailable=runtime_prep.NO_GLIBC
        if chosen and not chosen.glibc
        else runtime_prep.NOT_CONFIGURED,
    )


def _asker(conv):
    """The inbox's own permission card, held open (one card) until answered or idle."""

    def ask(argv, verdict, reason):
        end = time.monotonic() + conv.idle_s
        while not conv.cancel.is_set():
            got = conv.inbox.consent(argv, verdict, reason)
            if got is not None or time.monotonic() >= end:
                return got
        return None

    return ask


#: Where a stop's sentence turns to what the person does: "Install Ruby 3.1.4 yourself ...".
_REMEDY = re.compile(
    r'(?:^|(?<=[.!?] ))(?:If you have |Install |Raise |Reinstall |Free |Put |Set |Use |Add |Remove |'
    r'Check |Start |Run |Ask )'
)


def remedy(sentence: str) -> str:
    """The stop's own remedy -- from its first imperative sentence on -- or ''."""
    m = _REMEDY.search(sentence or '')
    return sentence[m.start() :].strip() if m else ''


def blocked(conv, sentence: str) -> dict:
    report = deploy_turn.report(conv, failed=sentence, cause=sentence)
    # Its own remedy, never the generic question, when the stop names one (R745).
    report['you_do'] = remedy(sentence) or report['you_do']
    conv.outcome = conv.redactor.event(
        {
            'verified': False,
            'partial': False,
            'blocked_by': sentence,
            'stop_report': report,
            'runbook': '',
            'commands': [],
            'end_check': [],
            'problems': [],
        }
    )
    conv._set('done')
    conv._emit({'event': 'done', 'outcome': conv.outcome})
    return conv.outcome


def stamp(conv) -> None:
    prepared, out = conv.prepared, conv.outcome
    if not prepared or not prepared.record or not isinstance(out, dict):
        return
    out['runtimes'] = dict(prepared.record)
    section = runtimes.runbook_section(prepared.resolved)
    book = out.get('runbook') or ''
    if section and book and section not in book:
        out['runbook'] = f'{book.rstrip()}\n\n{section}'
