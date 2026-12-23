"""A single, uniform trace of one extension build's journey — for WATCHING it work.

WHY THIS EXISTS AND WHY IT IS NOT logger.info EVERYWHERE. The extension pipeline
crosses four processes (browser -> django -> celery -> box worker) and each already logs
in its own idiom, so following ONE build meant reading four log shapes and joining
them by eye. These emit one greppable line per hop, in a fixed order, always naming
the build:

    [VARIC-TRACE] 03 ingest.accepted   build=bld_ab12 project=42 marks=6 plane=local

    watch it:  docker compose logs -f backend celery | grep VARIC-TRACE

OFF IN PRODUCTION, and not by discipline: `enabled()` reads settings.DEBUG, which is
False on every deployed box (config/settings.py reads DJANGO_DEBUG, default False).
VARIC_TRACE=1 forces it on for a box where DEBUG is off. Nothing here is load-bearing
— every call site works unchanged if this module is deleted.

NEVER TRACE A SECRET. The facts are ids, counts, statuses and reasons. Values a
customer typed (mark labels, page text, tokens) do not belong on this line: a trace
that leaks is worse than no trace, and this one is on by default in dev.
"""

import logging
import os

logger = logging.getLogger('varic.extension.trace')

_TAG = '[VARIC-TRACE]'


def enabled() -> bool:
    if os.environ.get('VARIC_TRACE'):
        return True
    try:
        from django.conf import settings

        return bool(settings.DEBUG)
    except Exception:
        # Settings not ready (import time, a management command): stay quiet rather
        # than crash a request for the sake of a debug line.
        return False


def trace(hop: str, event: str, **facts) -> None:
    """One hop. `hop` is the two-digit order key so a grep sorts into the real sequence."""
    if not enabled():
        return
    body = ' '.join(f'{k}={v}' for k, v in facts.items() if v is not None and v != '')
    logger.info('%s %s %-24s %s', _TAG, hop, event, body)
