"""Naming: the workspace's templates, their server-rendered dry-run, and a workstream's issue.

An `api.py` sibling — `router` IS api.py's router, so these routes register on import.

Naming is the WORKSPACE's (owner, 2026-12-15): set once, every project inherits it, none
overrides it. The pane hardcodes no template, no variable list and no default — it asks the
dry-run, which is the code that mints. A preview that disagreed with the mint would be worse
than no preview at all.
"""

from ninja import Body
from ninja.errors import HttpError

from integrations.tracker import tracker_for

from .. import (
    api,
    branch_naming,
    branch_naming_preview,
    commit_naming,
    issue_key_rule,
    issue_keys,
    trackers,
)
from ..api import router
from ..schemas import (
    IssueTrackerFillIn,
    NamingPreviewIn,
    StreamIssueIn,
    StreamOut,
    WorkspaceNamingIn,
)
from .members import _workspace_member_or_403

#: The dialog's preview shows the next workstream's id as `s<id>`: it is not known until the
#: workstream exists, and a guess would be wrong (a count would also tell any member how many
#: workstreams every workspace on this server has made). Minted with `_ID_MARK`, then marked.
PREVIEW_ID = 's<id>'
_ID_MARK = 'sqqidqq'
#: Where the key of a ticket the dialog will create goes: minted with `_TICKET_MARK` (a real
#: key's shape), shown as `PREVIEW_TICKET`. Display only — `<`/`>` never reach a minted name.
PREVIEW_TICKET = '<ticket_id>'
_TICKET_MARK = 'QQTICKETQQ-0'


def _member_or_404(request, workspace_id: int):
    """An outsider learns nothing, not even that the workspace exists."""
    try:
        return _workspace_member_or_403(request, workspace_id)
    except HttpError:
        raise HttpError(404, 'Workspace not found.') from None


def _naming_out(ws) -> dict:
    return {
        'branch_template': ws.branch_template,
        'pr_title_template': ws.pr_title_template,
        'commit_template': ws.commit_template,
        'require_issue_key': ws.require_issue_key,
        'issue_key_pattern': ws.issue_key_pattern,
        'issue_key_required_in': ws.issue_key_required_in,
        # What a refused push asked for while the rule was off; {} once it is on.
        'issue_key_suggestion': ws.issue_key_suggestion,
        'issue_tracker': ws.issue_tracker,
        'issue_tracker_scope': ws.issue_tracker_scope,
        'agents_create_issues': ws.agents_create_issues,
        # The trackers it could pick: the ones connected in Integrations.
        'trackers': [trackers.describe(t) for t in trackers.available(ws)],
        # The one in effect, maybe detected (R849). Read-only, and never a tracker call.
        'effective': _effective_out(trackers.effective(None, ws)),
    }


def _effective_out(e) -> dict:
    return {'tracker': e.tracker and e.tracker.id, 'scope': e.scope, 'detected': e.detected}


@router.get('/workspaces/{workspace_id}/naming/')
def get_naming(request, workspace_id: int):
    return _naming_out(_member_or_404(request, workspace_id).workspace)


@router.put('/workspaces/{workspace_id}/naming/')
def set_naming(request, workspace_id: int, payload: WorkspaceNamingIn):
    """Admins only: it names every project's work. Validated before anything is stored;
    InvalidTemplateError is a field-scoped 422 (config/urls.py)."""
    _member_or_404(request, workspace_id)
    ws = api._workspace_admin_or_403(request, workspace_id)
    ws.branch_template = branch_naming.validate_branch_template(payload.branch_template)
    ws.pr_title_template = branch_naming.validate_pr_title_template(payload.pr_title_template)
    ws.commit_template = commit_naming.validate_commit_template(payload.commit_template)
    ws.issue_key_pattern, ws.issue_key_required_in = issue_key_rule.validate(
        payload.require_issue_key, payload.issue_key_pattern, payload.issue_key_required_in
    )
    ws.require_issue_key = payload.require_issue_key
    ws.agents_create_issues = payload.agents_create_issues
    was = (ws.issue_tracker, ws.issue_tracker_scope)
    ws.issue_tracker, ws.issue_tracker_scope = trackers.validate_choice(
        ws, payload.issue_tracker, payload.issue_tracker_scope
    )
    # Saving another field leaves a detected tracker detected; changing it makes it the admin's.
    ws.issue_tracker_detected &= was == (ws.issue_tracker, ws.issue_tracker_scope)
    if ws.require_issue_key:
        ws.issue_key_suggestion = {}
    ws.save()
    return _naming_out(ws)


@router.post('/workspaces/{workspace_id}/naming/preview/')
def naming_preview(request, workspace_id: int, payload: NamingPreviewIn):
    """Render the templates against the fixed sample. Writes nothing. An invalid template is
    NOT an error status: the pane shows it under the field while the user keeps typing."""
    _member_or_404(request, workspace_id)
    return branch_naming_preview.naming_preview(
        payload.branch_template, payload.pr_title_template, commit_template=payload.commit_template
    )


@router.post('/branch-preview/')
def stream_branch_preview(request, project_id: int, payload: dict = Body(...)):
    """The branch a New-workstream dialog would mint, `{branch}`; `{id}` is a stand-in
    shown as `PREVIEW_ID` — a preview, not a reservation. A keyed name has no id: exact. With
    no key but `create_issue`, the ticket to be created sits where its key will, as
    `PREVIEW_TICKET`."""
    project = api.get_project_or_404(request, project_id)
    raw = str(payload.get('issue_key') or '').strip()
    key = issue_keys.clean_key(raw) if raw else ''
    if not key and payload.get('create_issue') is True:
        key = _TICKET_MARK
    target = str(payload.get('target_branch') or '') or project.default_branch
    branch = branch_naming.mint_branch(
        str(payload.get('name') or ''),
        _ID_MARK,
        f'runner/stream-{_ID_MARK[1:]}',
        template=issue_keys.naming(project).branch_template,
        target=target,
        taken=lambda b: api._branch_taken(project, b),
        issue=key,
    )
    marks = ((_TICKET_MARK, PREVIEW_TICKET), (_ID_MARK, PREVIEW_ID), (_ID_MARK[1:], PREVIEW_ID[1:]))
    for mark, shown in marks:
        branch = branch.replace(mark, shown)
    return {'branch': branch}


@router.put('/streams/{stream_id}/issue/', response=StreamOut)
def link_issue(request, stream_id: int, project_id: int, payload: StreamIssueIn):
    """Link (or replace) the workstream's implementing issue. It reaches the pull request title
    and body; the branch is named again only when the workspace requires the key there and
    nothing has run on it yet (`issue_key_rule.on_link`)."""
    project = api.get_project_or_404(request, project_id)
    stream = api.get_stream_or_404(request, project, stream_id)
    notice = trackers.attach(stream, issue_keys.clean_key(payload.issue_key), request.user)
    issue_key_rule.on_link(stream)
    out = api._stream_to_out(stream)
    out.notice = notice
    return out


@router.post('/chat/{conversation_id}/link-issue/', response=StreamOut)
def link_chat_issue(request, conversation_id: str, project_id: int, payload: StreamIssueIn):
    """ "Link UF-1394 to this workstream", offered on a ticket drafted in its chat. General
    chat has no workstream, so no issue."""
    from .. import conversation_access

    project = api.get_project_or_404(request, project_id)
    conversation = conversation_access.conversation_or_404(
        request.user, conversation_id, project=project, write=True
    )
    if conversation.stream is None:
        raise HttpError(400, 'General chat has no workstream to link a ticket to.')
    stream = conversation.stream
    notice = trackers.attach(stream, issue_keys.clean_key(payload.issue_key), request.user)
    issue_key_rule.on_link(stream)
    out = api._stream_to_out(stream)
    out.notice = notice
    return out


def _asked(t, listed) -> dict:
    scopes = None if listed is None else [
        {'value': s.value, 'label': t.scope_name(s.value), 'name': s.name} for s in listed
    ]  # fmt: skip
    return {'id': t.id, 'name': t.name, 'noun': t.noun, 'scope_label': t.scope_label,
            'scopes': scopes}  # fmt: skip


@router.get('/issue-tracker/')
def project_tracker(request, project_id: int):
    """The New-workstream dialog's question: may it offer "create one", and where? `tracker`
    is the one in effect (`trackers.effective`), with where its new tickets go — found now, at
    most `LOOKUP_SECONDS`, and stored — else null. `ask`: what the dialog asks once when Varic
    cannot tell (the trackers, each with its listed places or null for free text). `required`:
    the workspace requires a ticket key (work without one waits until a key is linked)."""
    project = api.get_project_or_404(request, project_id)
    e = trackers.effective(project)
    t, scope, ask = e.tracker, e.scope, None
    if e.ask:
        listed = [trackers.list_scopes(c, project) for c in e.ask]
        ask = {'trackers': [_asked(c, lst) for c, lst in zip(e.ask, listed, strict=True)]}
    elif t is not None and t.create and not scope:
        scope, listed = trackers.find_scope(t, project)
        if not scope:
            ask = {'trackers': [_asked(t, listed)]}
    offer = t and {
        'name': t.name, 'noun': t.noun, 'can_create': t.create is not None, 'scope': scope,
        'scope_label': t.scope_name(scope), 'detected': e.detected,
    }  # fmt: skip
    return {
        'tracker': offer,
        'ask': ask,
        'required': bool(issue_keys.naming(project).require_issue_key),
    }


@router.post('/issue-tracker/')
def fill_project_tracker(request, project_id: int, payload: IssueTrackerFillIn):
    """The dialog's question answered, by any member: stored only while the workspace has no
    tracker an admin chose (`trackers.fill_empty`), else 409 and the dialog reads it again."""
    project = api.get_project_or_404(request, project_id)
    ws = project.workspace
    t = tracker_for(payload.tracker)
    if ws is None or t is None or t not in trackers.available(ws):
        raise HttpError(422, 'Connect it in Integrations first.')
    if trackers.implicit(t):  # only an admin makes it the tracker (Settings)
        raise HttpError(422, 'Only an admin can pick it, in Workspace settings › Branches & PRs.')
    scope = payload.scope.strip()[:200]
    listed = trackers.list_scopes(t, project) if scope else None
    if not scope or (listed is not None and scope not in {s.value for s in listed}):
        raise HttpError(422, f'Say which {t.scope_label} new tickets go to.')
    if not trackers.fill_empty(ws, t, scope):
        raise HttpError(409, 'This workspace’s ticket tracker was just set.')
    return {'tracker': t.id, 'scope': scope}


@router.delete('/streams/{stream_id}/issue/', response=StreamOut)
def unlink_issue(request, stream_id: int, project_id: int):
    project = api.get_project_or_404(request, project_id)
    stream = api.get_stream_or_404(request, project, stream_id)
    issue_keys.unlink(stream)
    issue_key_rule.on_link(stream)
    return api._stream_to_out(stream)
