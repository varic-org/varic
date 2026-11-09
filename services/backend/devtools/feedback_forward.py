"""Feedback given in the desktop app, sent on to the hosted server where the team reads it.

Only where `settings.FEEDBACK_FORWARD_URL` is set, which is the desktop profile started
with the hosted origin (`config/settings_desktop.py`). Hosted has no such setting: its own
`POST /feedback/` IS the destination, and nothing here runs.

The row is kept on this machine either way and carries what happened to it
(`Feedback.forward_state`): `pending` until tried, then `sent` or `failed`. `send_unsent`
runs off the request (`core.background`) each time feedback is given and takes every row
not yet `sent`, oldest first, so one given while offline goes with the next one. The first
row the server cannot be reached for ends the pass: the rest would wait out the same
timeout for the same answer.

What leaves: the six fields the form sent, and the app's shared `X-Voice-Token` when it
has one -- what the old local server passed through, and nothing else. No session, no
cookie, no project, no credential.
"""

from __future__ import annotations

import logging
from datetime import timedelta

import requests
from django.conf import settings
from django.utils import timezone

from .models import Feedback

log = logging.getLogger('varic.devtools')

PENDING, SENT, FAILED = 'pending', 'sent', 'failed'
BATCH = 20
TIMEOUT = 20
#: A row older than this is not tried again; it stays `failed` on this machine.
GIVE_UP_AFTER = timedelta(days=7)


def url() -> str:
    return getattr(settings, 'FEEDBACK_FORWARD_URL', '')


def send_unsent() -> None:
    target = url()
    if not target:
        return
    token = getattr(settings, 'FEEDBACK_FORWARD_TOKEN', '')
    rows = Feedback.objects.filter(
        forward_state__in=(PENDING, FAILED), created_at__gte=timezone.now() - GIVE_UP_AFTER
    ).order_by('id')[:BATCH]
    for row in rows:
        payload = {
            'type': row.type,
            'body': row.body,
            'source': row.source,
            'app_version': row.app_version,
            'page': row.page,
            'logs': row.logs,
        }
        try:
            status = requests.post(
                target,
                json=payload,
                headers={'X-Voice-Token': token} if token else {},
                timeout=TIMEOUT,
                allow_redirects=False,
            ).status_code
        except requests.RequestException as exc:
            status = None
            log.warning('[devtools] feedback %s not sent: %s', row.pk, type(exc).__name__)
        sent = status is not None and 200 <= status < 300
        Feedback.objects.filter(pk=row.pk).update(forward_state=SENT if sent else FAILED)
        if status is None:
            return
        if not sent:
            log.warning('[devtools] feedback %s refused by the server: HTTP %s', row.pk, status)
