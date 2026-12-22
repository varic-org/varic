"""The inbound Slack endpoint: the Events API webhook. Fails closed on signing and acks
inside 3 seconds.

`router` IS api_workflow.py's router, read once at module scope through the late-bound
view: api_workflow.py binds it before it imports this module. Importing this module is what
REGISTERS the route.
"""

import json
import os

from ninja.errors import HttpError

from .api_workflow_ns import aw
from .models import Connection
from .slack_ingest import ingest_event

router = aw.router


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
    revoked token that nothing can ever retire, which is why `slack_team.connection_for`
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
    """Inbound Slack Events API: lifecycle events, messages and mentions.

    Fail-closed signing: VARIC_SLACK_SIGNING_SECRET is REQUIRED (no unverified dev
    fallback) because an inbound message can spend money. The 3-second ack is
    unconditional: the work is queued on the agents' inbox.
    """
    from .slack import verify_signature

    body = request.body or b'{}'
    secret = os.environ.get('VARIC_SLACK_SIGNING_SECRET')
    if not secret:
        # Fail closed: refuse to serve at all rather than accept unsigned events.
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
    return ingest_event(payload)
