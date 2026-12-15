"""Naming: the workspace's templates, their server-rendered dry-run, and a workstream's issue.

An `api.py` sibling — `router` IS api.py's router, so these routes register on import.

Naming is the WORKSPACE's (owner, 2026-12-15): set once, every project inherits it, none
overrides it. The pane hardcodes no template, no variable list and no default — it asks the
dry-run, which is the code that mints. A preview that disagreed with the mint would be worse
than no preview at all.
"""

from ninja import Body
from ninja.errors import HttpError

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
from ..schemas import NamingPreviewIn, StreamIssueIn, StreamOut, WorkspaceNamingIn
from .members import _workspace_member_or_403

#: The dialog's preview shows the next workstream's id as `s…`: it is not known until the
#: workstream exists, and a guess would be wrong (a count would also tell any member how many
#: workstreams every workspace on this server has made). Minted with `_ID_MARK`, then marked.
PREVIEW_ID = 's…'
_ID_MARK = 'sqqidqq'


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
    }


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
    ws.issue_tracker, ws.issue_tracker_scope = trackers.validate_choice(
        ws, payload.issue_tracker, payload.issue_tracker_scope
    )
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
    shown as `PREVIEW_ID` — a preview, not a reservation. A keyed name has no id: exact."""
    project = api.get_project_or_404(request, project_id)
    raw = str(payload.get('issue_key') or '').strip()
    key = issue_keys.clean_key(raw) if raw else ''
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
    return {'branch': branch.replace(_ID_MARK, PREVIEW_ID).replace(_ID_MARK[1:], PREVIEW_ID[1:])}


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


@router.get('/issue-tracker/')
def project_tracker(request, project_id: int):
    """The New-workstream dialog's question: may it offer "create one"? `{tracker}` is
    `{name, can_create}` for the workspace's chosen, still-connected tracker, else null; and
    `required`: the workspace requires a ticket key, so the dialog says so rather than
    "optional" (work without one waits until a key is linked)."""
    project = api.get_project_or_404(request, project_id)
    t, _ = trackers.chosen(project)
    return {
        'tracker': t and {'name': t.name, 'can_create': t.create is not None},
        'required': bool(issue_keys.naming(project).require_issue_key),
    }


@router.delete('/streams/{stream_id}/issue/', response=StreamOut)
def unlink_issue(request, stream_id: int, project_id: int):
    project = api.get_project_or_404(request, project_id)
    stream = api.get_stream_or_404(request, project, stream_id)
    issue_keys.unlink(stream)
    issue_key_rule.on_link(stream)
    return api._stream_to_out(stream)
