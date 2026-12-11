"""The two inbound Slack endpoints: the Events API mention and the in-thread
Approve/Reject buttons. Both fail closed on signing and ack inside 3 seconds.

Lifted verbatim out of `api_workflow.py` (2026-08-22 file-size paydown).

`router` IS api_workflow.py's router, read once at module scope through the late-bound
view — api_workflow.py binds it before it imports this module, and the decorators below
stay byte-identical because of it. Importing this module is what REGISTERS these routes;
api_workflow.py imports the route modules last, and that import order is the registration
order. Everything else api_workflow defines is read as `aw.<name>` — one address per
helper, never a by-value import, so a test that patches `agentbuilder.api_workflow.<name>`
reaches the real call site.

`_slack_dedup_seen` is the one that PROVES the rule rather than illustrating it:
`test_slack_webhook` patches it as `agentbuilder.api_workflow._slack_dedup_seen`,
and `slack_webhook` below calls it as `aw._slack_dedup_seen` for exactly that
reason — a by-value import here would leave both of those tests passing while
pinning nothing.
"""

import json
import os
import threading
import time

from ninja.errors import HttpError

from .api_workflow_ns import aw
from .models import Connection
from .slack_ingest import ingest_event, ingest_interaction

router = aw.router


# --- Slack webhook (app_mention fires the slack.mention workflow) -------------

# The desktop profile's latch (`BACKGROUND_BACKEND == 'threads'`: no redis). In this
# process, which is the only one there: `config/gunicorn_desktop.py` runs one worker. Same
# set-if-absent and TTL as the redis keys; a restart forgets every latch.
_local_latch = {}  # key -> monotonic expiry
_local_latch_lock = threading.Lock()


def _local_dedup_seen(keys, ttl) -> bool:
    now = time.monotonic()
    with _local_latch_lock:
        for k in [k for k, expires in _local_latch.items() if expires <= now]:
            del _local_latch[k]
        seen = False
        for k in keys:
            if k and k in _local_latch:
                seen = True
            elif k:
                _local_latch[k] = now + ttl
        return seen


def _slack_dedup_seen(*keys, ttl=3600, on_error=False) -> bool:
    """True if ANY key was already seen (marking all unseen keys). Guards against
    Slack's at-least-once retries (event_id) AND message-edit re-fires (channel:ts,
    which mints a fresh event_id). Redis SETNX with a 1h TTL — comfortably past
    Slack's retry horizon (1m/5m/30m).

    `on_error` IS THE ANSWER FOR A LATCH NOBODY CAN TAKE, and it is a parameter because
    the two callers need OPPOSITE ones. The mention dedup fails OPEN (the default): a
    redis outage that dropped mentions would cost the user a run they asked for, and the
    seeded graph gates spend behind an approval node, so a rare double-classify cannot
    double-spend on its own. `tasks_slack._say_once` fails CLOSED: an outage that
    made its latch untakeable had varic repeat the same notice on every mention. One shared direction served one caller
    and silently broke the other's whole guarantee.
    """
    import redis
    from django.conf import settings

    if settings.BACKGROUND_BACKEND == 'threads':
        return _local_dedup_seen(keys, ttl)
    try:
        r = redis.Redis.from_url(settings.CELERY_BROKER_URL)
        seen = False
        for k in keys:
            if k and not r.set(f'slack:seen:{k}', '1', nx=True, ex=ttl):
                seen = True
        return seen
    except Exception as exc:  # pragma: no cover - redis outage path
        print(f'[slack-webhook] dedup redis error: {exc}', flush=True)
        return on_error


def _slack_dedup_clear(*keys) -> None:
    """RELEASE keys this process latched and then could not use.

    The counterpart to taking a latch BEFORE the work it guards. That order is right —
    at-most-once is the safe direction for a post — but only if a latch taken for work
    that then FAILED is given back: `_say_once` held its key for a week on
    one transient `ratelimited`, which is the same permanent silence this whole change
    exists to end. Best-effort by construction: a release nobody can make is not an error,
    it just leaves the key to expire on its own TTL.
    """
    import redis
    from django.conf import settings

    if settings.BACKGROUND_BACKEND == 'threads':
        with _local_latch_lock:
            for k in keys:
                _local_latch.pop(k, None)
        return
    try:
        r = redis.Redis.from_url(settings.CELERY_BROKER_URL)
        for k in keys:
            if k:
                r.delete(f'slack:seen:{k}')
    except Exception as exc:  # pragma: no cover - redis outage path
        print(f'[slack-webhook] dedup release error: {exc}', flush=True)


#: What an ended Slack grant records on the row. PUBLISHED — `public_config` is plaintext
#: and the browser reads it back — so it is a fixed sentence naming nothing secret, the same
#: contract `credentials_core.validate` holds itself to.
GRANT_ENDED = (
    'Slack ended this app\u2019s access to the workspace (it was uninstalled, or its token '
    'was revoked). Reconnect to sign in again.'
)


def _mark_grant_expired(team_id, app_id: str = '', own: bool = False) -> int:
    """MARK every connection holding this workspace's token as an ended grant. Returns how
    many. It used to DELETE them, and that was the bug.

    THE ROW IS NOT THE GRANT. Deleting destroyed every SETTING beside the dead token (the
    approvers, the team binding), so re-installing the app to pick up new scopes came back
    to a fresh row that had lost them. Reconnecting cannot restore what no longer exists.

    `stamps()` and the `grant_expired` flag, never a second spelling for the same idea: this
    is the state a GitHub 401 already records, so the row classifies as `expired` through the
    one reader (`credentials_core.state`) and the Integrations screen offers it Reconnect
    exactly as it does for GitHub — Slack was the outlier. The secret is LEFT WHERE IT IS,
    because `expired` means "this is the right account, sign in to it again"; the reconnect
    overwrites it, and `stamps()` always writes `grant_expired` so the flag clears itself.

    BY TEAM, which was wrong for a delete and is right for a mark: every row holding that
    workspace's token really is dead, and saying so costs nothing that a reconnect cannot
    undo. Reviving is the callback's job, and it revives only the project whose consent was
    actually completed.

    WHAT THIS CANNOT REACH, stated because the gap has teeth: a row with no `team_id` — the
    filter is the team, and nothing else in the product can mark a Slack grant dead either.
    `token_expires_at` and `refresh_token` are written by the callback and read by NOTHING,
    there is no vendor probe for a Slack token (`checkable('slack', …)` is False), so THIS
    WEBHOOK IS THE ONLY SIGNAL A GRANT HAS ENDED. A teamless row would therefore hold a
    revoked token that nothing can ever retire, which is why `_resolve_slack_connection`
    refuses to route to one rather than leaving this docstring to promise what it cannot do.

    ONLY THE APP THAT WAS REMOVED. Varic's app and a workspace's own app may both sit on one
    team, so a row is marked when it holds `app_id` (the event's `api_app_id`); a row with no
    `app_id` on record goes by its kind -- an own app's socket (`own`) speaks for own-app
    rows, Varic's webhook for the rest.
    """
    from django.utils import timezone

    from credentials_core import Verdict, stamps
    from devtools.slack_own_app import own_app

    def same(conn) -> bool:
        held = (conn.public_config or {}).get('app_id')
        return held == app_id if (held and app_id) else own_app(conn) == own

    rows = [c for c in Connection.objects.filter(integration='slack', public_config__team_id=team_id)
            if same(c)]  # fmt: skip
    for conn in rows:
        conn.public_config = {
            **(conn.public_config or {}),
            **stamps(Verdict(False, None, GRANT_ENDED, expired=True), timezone.now().isoformat()),
        }
        conn.save(update_fields=['public_config'])
    return len(rows)


@router.post('/webhook/slack/', auth=None)
def slack_webhook(request):
    """Inbound Slack Events API (Phase 0 dogfood). `app_mention` only.

    Fail-closed signing: VARIC_SLACK_SIGNING_SECRET is REQUIRED (no unverified dev
    fallback, unlike the GitHub hook) because an inbound mention can spend money. The
    3-second ack is unconditional — every unit of real work is enqueued to celery.
    Filters, in order: url_verification handshake → signature → Slack retries →
    non-app_mention → bot/self messages → event_id + channel:ts dedup → enqueue.
    """
    from .slack import verify_signature

    body = request.body or b'{}'
    secret = os.environ.get('VARIC_SLACK_SIGNING_SECRET')
    if not secret:
        # Fail closed: refuse to serve at all rather than accept unsigned spend triggers.
        raise HttpError(503, 'Slack integration not configured (signing secret unset)')
    if not verify_signature(
        body,
        request.headers.get('X-Slack-Request-Timestamp', ''),
        request.headers.get('X-Slack-Signature', ''),
        secret,
    ):
        raise HttpError(401, 'invalid signature')

    try:
        payload = json.loads(body)
    except Exception:
        raise HttpError(400, 'invalid JSON body')

    if payload.get('type') == 'url_verification':
        return {'challenge': payload.get('challenge')}

    # Slack redelivers on a slow/failed ack (X-Slack-Retry-Num); the first delivery
    # was already accepted, so never re-enqueue a retry.
    if request.headers.get('X-Slack-Retry-Num'):
        return {'ok': True, 'ignored': 'retry'}
    return ingest_event(payload, workflow=True)


# --- Slack interactivity (in-thread Approve / Reject buttons) ----------------


@router.post('/webhook/slack/interactions/', auth=None)
def slack_interactions(request):
    """Slack interactive components (block_actions from the Approve/Reject buttons).
    Same fail-closed signing as the events webhook. Interaction payloads are
    form-encoded with a `payload` JSON field. 3-second ack: settle happens async."""
    import urllib.parse

    from .slack import verify_signature

    body = request.body or b''
    secret = os.environ.get('VARIC_SLACK_SIGNING_SECRET')
    if not secret:
        raise HttpError(503, 'Slack integration not configured (signing secret unset)')
    if not verify_signature(
        body,
        request.headers.get('X-Slack-Request-Timestamp', ''),
        request.headers.get('X-Slack-Signature', ''),
        secret,
    ):
        raise HttpError(401, 'invalid signature')

    raw = urllib.parse.parse_qs(body.decode('utf-8', 'replace')).get('payload', ['{}'])[0]
    try:
        payload = json.loads(raw)
    except Exception:
        raise HttpError(400, 'invalid payload')
    return ingest_interaction(payload)
