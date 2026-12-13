"""The "Add to Slack" install: a session-authed start that signs the project into
`state`, and the callback Slack redirects the browser back to.

Lifted verbatim out of `api_workflow.py` (2026-08-22 file-size paydown).

`router` IS api_workflow.py's router, read once at module scope through the late-bound
view — api_workflow.py binds it before it imports this module, and the decorators below
stay byte-identical because of it. Importing this module is what REGISTERS these routes;
api_workflow.py imports the route modules last, and that import order is the registration
order. Everything else api_workflow defines is read as `aw.<name>` — one address per
helper, never a by-value import, so a test that patches `agentbuilder.api_workflow.<name>`
reaches the real call site.
"""

import logging

from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from credentials_core import Verdict, row_state, stamps, usable
from devtools import this_computer
from devtools.connection_scope import mode_of
from devtools.credresolve.store import scope_q
from devtools.models import Project, Workspace, WorkspaceMembership

from .api_workflow_ns import aw
from .models import Connection

router = aw.router
logger = logging.getLogger('varic.agentbuilder')


# --- Slack "Add to Slack" OAuth (logged-in-first) ----------------------------


@router.get('/slack/oauth/start/')
def slack_oauth_start(request, project_id: int | None = None, workspace_id: int | None = None):
    """Begin the OAuth install for a workspace (or, from a project, its workspace).
    Session-authed + membership-checked; the workspace (or project) id is signed into
    `state` (CSRF + where-to) since the callback binds to it. Returns the Slack consent URL
    for the browser to navigate to."""
    from django.conf import settings
    from django.core import signing

    from .slack import oauth_authorize_url

    if not (settings.SLACK_CLIENT_ID and settings.SLACK_CLIENT_SECRET):
        raise HttpError(503, 'Slack OAuth is not configured')
    if not (settings.SLACK_OAUTH_REDIRECT_URI and settings.SLACK_OAUTH_SUCCESS_URL):
        raise HttpError(
            503,
            'Slack OAuth is not configured: set SLACK_OAUTH_REDIRECT_URI and SLACK_OAUTH_SUCCESS_URL',
        )
    if project_id is not None:
        project = aw._get_project(request, project_id)  # 404s if not the caller's project
        state = signing.dumps({'project_id': project.id}, salt='slack-oauth')
    else:
        from devtools.api.projects import _active_workspace_or_403

        workspace = _active_workspace_or_403(request, workspace_id)
        state = signing.dumps({'workspace_id': workspace.id}, salt='slack-oauth')
    return {'url': oauth_authorize_url(state)}


@router.get('/slack/oauth/callback/', auth=None)
def slack_oauth_callback(request, code: str = None, state: str = None, error: str = None):
    """Slack redirects the browser here after consent. Auth=None — trust comes from
    the SIGNED state (minted by the ownership-checked start endpoint), not the
    session, so it survives the cross-site redirect. Exchanges the code and stores
    the bot token on the workspace's encrypted Slack Connection, keeping its approvers. Always redirects the browser back to the app."""
    from django.conf import settings
    from django.core import signing
    from django.http import HttpResponseRedirect

    from .slack import oauth_exchange

    def _back(status, reason=''):
        """Every refusal below lands here. `reason` is a short opaque code — never a
        token, code or state — logged server-side and echoed to the app so the toast
        can say WHICH guard refused. Seven distinct failures used to collapse into one
        silent `?slack=error`, which made "why can't I connect Slack?" unanswerable
        without a database session."""
        if reason:
            logger.warning('[slack-oauth] refused: %s', reason)
        q = f'?slack={status}' + (f'&reason={reason}' if reason else '')
        return HttpResponseRedirect(f'{settings.SLACK_OAUTH_SUCCESS_URL}{q}')

    if error:
        return _back('error', 'slack_denied')
    if not code or not state:
        return _back('error', 'missing_code_or_state')
    try:
        data = signing.loads(state, salt='slack-oauth', max_age=900)  # 15-min CSRF window
    except signing.SignatureExpired:
        return _back('error', 'expired_state')
    except signing.BadSignature:
        return _back('error', 'bad_state')
    project, workspace = None, None
    if data.get('workspace_id') is not None:
        workspace = Workspace.objects.filter(id=data['workspace_id']).first()
        member = WorkspaceMembership.objects.filter(
            workspace=workspace, user_id=request.user.id, status=WorkspaceMembership.Status.ACTIVE
        )
        if workspace is None or not member.exists():
            return _back('error', 'not_a_member')
    else:
        project = Project.objects.filter(id=data.get('project_id'), deleted_at__isnull=True).first()
        if not project:
            return _back('error', 'no_project')
    # Bind COMPLETION to someone authorized for the project, not just to the state. The
    # session cookie rides Slack's top-level (SameSite=Lax) redirect, so request.user is
    # whoever clicked — AuthenticationMiddleware populates it even though this endpoint is
    # auth=None. This closes state fixation: a victim's valid state, replayed by a different
    # actor — or anonymously — is rejected.
    #
    # The test is WORKSPACE ACCESS, not ownership (2026-09-02). It used to be
    # `user.id == project.owner_id`, which disagreed with `slack_oauth_start` above: start
    # authorizes through `_get_project` → `Project.access_q`, so any active member of the
    # workspace could begin an install that the callback then always refused. Sent to Slack,
    # authorized there, bounced — with no way to tell why.
    #
    # Widening loses no security. A workspace member can already mint their own state for
    # this project through `start`, so completing someone else's grants them nothing they
    # could not do directly; the property that matters — an actor OUTSIDE the workspace, or
    # anonymous, cannot complete — is unchanged. Narrowing `start` instead would have left
    # members looking at an "Add to Slack" button that 404s, and would re-introduce the owner
    # clause `access_q` deliberately dropped ("a second clause would silently outlive their
    # departure").
    if project is not None and not (
        request.user.is_authenticated
        and Project.objects.filter(Project.access_q(request.user), id=project.id).exists()
    ):
        return _back('error', 'not_a_member')
    # THE ROW THIS INSTALL WRITES: the workspace's -- integrations connect once, and a project
    # that started the install is only naming its workspace (agentbuilder 0023).
    workspace = workspace or project.workspace
    try:
        tok = oauth_exchange(code)
    except Exception as exc:  # always redirect back — never 500 on a Slack/network/JSON error
        # exc is Slack's own error slug (bad_redirect_uri, invalid_code, …) or a network
        # error — the single most useful line in this file when an install fails.
        logger.warning('[slack-oauth] token exchange failed: %s', exc)
        return _back('error', 'exchange_failed')
    bot_token = tok.get('access_token')
    if not bot_token:  # ok:true without a bot token (user-token-only shape) — refuse
        return _back('error', 'no_bot_token')

    team = tok.get('team') or {}
    team_id = team.get('id')
    # One Slack team → one Varic workspace: refuse if this team is already bound to a
    # DIFFERENT workspace, so a mention can't route ambiguously / be hijacked onto another
    # workspace. Only other workspaces' rows count: this workspace's own row for the team is
    # the reconnect below, and no row belongs to a project any more (agentbuilder 0023), so
    # a soft-deleted project can no longer squat the slot.
    #
    # AN EXPIRED ROW IS NOT A BINDING, and that carve-out arrived with the revoke that
    # MARKS instead of deleting (`_mark_grant_expired`). The delete used to clear the slot
    # as a side effect; without this, the surviving expired row would refuse the very
    # reconnect it exists to invite — the workspace locked out by its own tombstone. The
    # slot is an AUTHORIZATION, and a grant Slack has already ended authorizes nothing.
    # `_resolve_slack_connection` skips those rows too, so one cannot make the live one
    # look ambiguous either.
    mode = mode_of(None)
    if team_id and any(
        usable(row_state(c.public_config, 'slack', mode))
        # Every other workspace's row: on the desktop, another hosted workspace's too.
        for c in Connection.objects.filter(
            integration='slack', public_config__team_id=team_id
        ).exclude(Q(workspace=workspace) & this_computer.scope_q())
    ):
        return _back('error', 'team_bound_elsewhere')

    # ONE SLACK TEAM PER WORKSPACE (R617). A reconnect of the workspace's team UPDATES its row
    # in place — the approvers survive below; only the token, the
    # team facts and the stamps are rewritten. Another team is refused: its events would
    # route through settings nobody configured for it.
    #
    # ONLY THIS WORKSPACE. A re-install mints one bot token, and another workspace's row for
    # the same team still holds the old one — but the signed `state` names ONE workspace, and
    # that consent is the whole scope of this callback's authority. The other workspace keeps
    # its `expired` row, which is a to-do with a Reconnect button on it.
    conn = Connection.objects.filter(scope_q(None, workspace), integration='slack').first()
    held = (conn.public_config or {}).get('team_id') if conn is not None else None
    if held and held != team_id:
        return _back('error', 'workspace_has_another_team')
    if conn is None:
        conn = Connection(
            workspace=workspace, integration='slack', name=team.get('name') or 'Slack'
        )
    conn.owner = request.user
    pub = dict(conn.public_config or {})  # keeps the approvers
    # `team_id` is the workspace binding every lookup is keyed on and `installed_by` marks a
    # row Add to Slack made (`devtools.slack_own_app.via`): `credentials_core.kept_keys('slack')`
    # reserves both (with `approvers`) so a form save cannot erase them. `team_name` and
    # `bot_user_id` are diagnostics.
    pub.update(
        {
            'team_id': team_id,
            'team_name': team.get('name'),
            'bot_user_id': tok.get('bot_user_id'),
            'app_id': tok.get('app_id') or '',
            'installed_by': request.user.id,
        }
    )
    # THE VENDOR ALREADY ANSWERED — RECORD IT. Slack minted this token seconds ago in
    # response to a consent the user completed, which is stronger evidence than any probe we
    # could run afterwards. Until now the callback wrote the row and stamped nothing, so
    # every installed Slack sat on `unchecked` forever: `POST /connections/{id}/validate/`
    # refuses it (there is no registry row for slack, so no vendor check from here), and a
    # state the product can enter and never leave is R291's own defect arriving from the
    # time axis. The exact twin of the desktop sign-in that called `revalidate` and threw the
    # answer away (c6f6a268).
    #
    # ONLY A SUCCESS IS STAMPED. Every refusal above returns before this line, and rightly:
    # a failed exchange says something about a CODE, not about the secret on this row — and
    # writing `validated_at: None` for it records a rejection Slack never made, which every
    # reader treats as a real failure. `stamps()` and never a hand-written key: a stamp under
    # a name the readers do not check is a credential that silently reads as never-validated.
    pub.update(stamps(Verdict(True, None, ''), timezone.now().isoformat()))
    sc = dict(conn.secret_config or {})
    sc['bot_token'] = bot_token
    user = tok.get('authed_user') or {}
    sc.pop('user_token', None)
    sc.pop('user_scopes', None)
    if user.get('access_token') and 'search:read' in (user.get('scope') or '').split(','):
        sc.update(user_token=user['access_token'], user_scopes=user['scope'])
    if 'scope' in tok:
        pub['slack_scopes'] = tok['scope']
    # Varic's app now answers for this team over the webhook: an own app's socket goes.
    sc.pop('app_token', None)
    # Token rotation (only present when the Slack app enables it): keep the refresh
    # token + expiry so a future refresher can renew before the 12h expiry.
    if tok.get('refresh_token'):
        sc['refresh_token'] = tok['refresh_token']
    if tok.get('expires_in'):
        import time

        pub['token_expires_at'] = int(time.time()) + int(tok['expires_in'])
    conn.public_config = pub
    conn.secret_config = sc
    conn.save()
    return _back('connected')
