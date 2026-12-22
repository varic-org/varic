"""Streams (UI): CRUD, sync, ship, conflicts and the Changes pane.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from integrations.tracker import TrackerError

from .. import (
    api,
    branch_claim,
    branch_naming,
    issue_keys,
    local_box,
    local_changes,
    stream_diff,
    trackers,
    workstream_chat,
)
from ..models import DevToolsConversation, DevToolsTicket, RunSession
from ..schemas import (
    FilePatchOut,
    ResolveConflictRequest,
    StaleHeadOut,
    StreamChangesOut,
    StreamCreate,
    StreamOut,
    StreamUpdate,
)
from ..slugs import repo_path

router = api.router


@router.get('/streams/', response=list[StreamOut])
def list_streams(request, project_id: int):
    project = api.get_project_or_404(request, project_id)
    streams = (
        RunSession.objects.filter(project=project, auto_close=False)
        # Active streams PLUS recently-shipped ones (closed + a shipped state) so the UI can
        # render a "✓ Shipped" marker instead of the stream silently vanishing on ship (dogfood F23).
        # Includes SHIPPED_TO_BRANCH (FB-3) so a branch-ship doesn't vanish either.
        # Discarded/archived streams (closed, not shipped) stay excluded.
        .filter(
            Q(status=RunSession.Status.ACTIVE)
            | Q(
                merge_state__in=[
                    RunSession.MergeState.SHIPPED,
                    RunSession.MergeState.SHIPPED_TO_BRANCH,
                ]
            )
        )
        .order_by('-created_at')
    )
    return [api._stream_to_out(s) for s in streams]


@router.post('/streams/', response=StreamOut)
def create_stream(request, payload: StreamCreate, project_id: int):
    project = api.get_project_or_404(request, project_id)
    name = (payload.name or '').strip()
    if not name:
        raise HttpError(400, 'Workstream name is required')
    if payload.chat and (why := workstream_chat.refusal(project)):
        raise HttpError(409, why)
    target_branch = api._normalize_target_branch(project, payload.target_branch)
    work_branch = api._normalize_work_branch(project, payload.work_branch, target_branch)
    key = issue_keys.clean_key(payload.issue_key) if (payload.issue_key or '').strip() else ''
    if payload.chat and not key and not payload.create_issue and issue_keys.naming(project).require_issue_key:  # fmt: skip
        raise HttpError(400, 'This workspace requires a ticket. Link one or create one.')
    # The tracker first, before any row: no network call sits between creating the workstream
    # and storing its branch, and a create that fails leaves nothing behind.
    try:
        found = trackers.resolve(project, key, payload.create_issue, name)
    except TrackerError as exc:
        raise HttpError(502, str(exc)) from None
    with transaction.atomic():
        stream = RunSession.objects.create(
            owner=project.owner,
            project=project,
            name=name,
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            target_branch=target_branch,  # FB-3: chosen at creation, then immutable
            user_owned_branch=bool(work_branch),
        )
        notice = trackers.apply(stream, key, found, request.user)
        key = issue_keys.key_of(stream)
        # FB-27/FB-30: the user's own branch when they picked one, else varic mints its own,
        # shaped by the workspace's template. `{ticket}` is empty here BY CONSTRUCTION — a
        # stream is created before it has any tickets. The issue key exists only now, which
        # is why it has to be given at creation to reach the branch.
        branch_claim.store(
            stream,
            lambda: (
                work_branch
                or branch_naming.mint_branch(
                    name,
                    f's{stream.id}',
                    f'runner/stream-{stream.id}',
                    template=issue_keys.naming(project).branch_template,
                    target=target_branch or project.default_branch,
                    taken=lambda b: api._branch_taken(project, b),
                    issue=key,
                )
            ),
        )
    if payload.chat:
        workstream_chat.start(stream, request.user)
    out = api._stream_to_out(stream)
    out.notice = notice
    return out


@router.patch('/streams/{stream_id}/', response=StreamOut)
def update_stream(request, stream_id: int, payload: StreamUpdate, project_id: int):
    project = api.get_project_or_404(request, project_id)
    stream = api.get_stream_or_404(request, project, stream_id)
    name = (payload.name or '').strip()
    if not name and (payload.name is not None or payload.approvals is None):
        raise HttpError(400, 'Workstream name is required')
    if payload.approvals is not None:
        if stream.build_session is None:
            raise HttpError(400, 'Only a workstream built by chatting has this setting.')
        try:
            workstream_chat.ask_as(stream, payload.approvals)
        except ValueError as e:
            raise HttpError(400, str(e)) from e
    if name:
        stream.name = name
        stream.save(update_fields=['name'])
    return api._stream_to_out(stream)


@router.post('/streams/{stream_id}/archive/', response=StreamOut)
def archive_stream(request, stream_id: int, project_id: int):
    project = api.get_project_or_404(request, project_id)
    stream = api.get_stream_or_404(request, project, stream_id)
    with transaction.atomic():
        stream.status = RunSession.Status.CLOSED
        stream.closed_at = timezone.now()
        stream.save(update_fields=['status', 'closed_at'])
        # Done tickets stay on the archived stream (its done_count is history). Its still-open
        # tickets detach back to General so they aren't stranded on a closed stream.
        stayed = list(DevToolsTicket.objects.filter(stream=stream, status='done'))
        stayed_ids = {t.id for t in stayed}
        moved = list(DevToolsTicket.objects.filter(stream=stream).exclude(status='done'))
        moved_ids = {t.id for t in moved}
        for t in moved:
            # A moved (→ General) ticket that still lists a done prereq LEFT BEHIND on the
            # archived stream would become a permanent cross-lane edge (same-lane invariant
            # + run-time gate ⇒ blocked forever). Those prereqs are already done, so drop
            # them — the work is complete and its lane is being closed.
            kept = [p for p in (t.prerequisites or []) if p not in stayed_ids]
            t.stream = None
            if kept != (t.prerequisites or []):
                t.prerequisites = kept
                t.save(update_fields=['stream', 'prerequisites'])
            else:
                t.save(update_fields=['stream'])
        # The reverse leak (bughunter H1): a DONE ticket that STAYS on the archived stream but
        # lists a MOVED (→ General) ticket as a prereq is left cross-lane (stayer's lane vs the
        # now-General prereq). The stayer keeps its stream for provenance, so strip only the
        # references that just left the lane; edges between two stayers stay same-lane and are
        # preserved untouched.
        for t in stayed:
            kept = [p for p in (t.prerequisites or []) if p not in moved_ids]
            if kept != (t.prerequisites or []):
                t.prerequisites = kept
                t.save(update_fields=['prerequisites'])
    return api._stream_to_out(stream)


@router.delete('/streams/{stream_id}/', response={204: None})
def discard_stream(request, stream_id: int, project_id: int):
    """Permanently DELETE a stream (irreversible; distinct from archive's soft-close). Its
    tickets move back to General (the work survives); its chat (conversations + messages) is
    deleted with it; then the RunSession is dropped."""
    project = api.get_project_or_404(request, project_id)
    stream = api.get_stream_or_404(request, project, stream_id)
    # The ROW goes; the git ref does not. It is still on the remote, frequently with an
    # open pull request, because discarding a stream is not consent to delete refs from
    # somebody's repository — so the name stays refused after the row that proves varic
    # minted it is gone (`RetiredBranch`, and `_varic_minted_here`'s "must survive the
    # hand-over" rule, which survived adoption but not deletion).
    api._retire_branch(stream)
    # Tickets survive — explicitly detach ALL of them to General (the FK is SET_NULL, so the
    # delete below would do it anyway; being explicit keeps the intent obvious).
    DevToolsTicket.objects.filter(stream=stream).update(stream=None)
    # Delete the stream's chat with it (cascades to messages).
    DevToolsConversation.objects.filter(stream=stream).delete()
    stream.delete()
    return 204, None


@router.post('/streams/{stream_id}/sync/', response=StreamOut)
def sync_stream(request, stream_id: int, project_id: int):
    """Request a rebase-onto-main + re-validate for this stream; the runner picks up the
    merge-op and reports back. Valid from idle/conflict (not while already syncing/shipping)."""
    project = api.get_project_or_404(request, project_id)
    stream = api.get_stream_or_404(request, project, stream_id)
    if stream.merge_state in (RunSession.MergeState.SYNCING, RunSession.MergeState.SHIPPING):
        raise HttpError(409, 'A merge operation is already in progress for this workstream')
    stream.merge_state = RunSession.MergeState.SYNCING
    stream.conflict_detail = ''
    stream.conflict_options = []
    stream.conflict_choice = ''
    stream.merge_lease_expires_at = None
    stream.save(
        update_fields=[
            'merge_state',
            'conflict_detail',
            'conflict_options',
            'conflict_choice',
            'merge_lease_expires_at',
        ]
    )
    return api._stream_to_out(stream)


@router.post('/streams/{stream_id}/ship/', response=StreamOut)
def ship_stream(request, stream_id: int, project_id: int):
    """Request merge of this stream into main. Blocked when behind main (must Sync first —
    the merge-queue 'current before merge' rule). Rejected when the stream has no tickets or
    any ticket isn't done ('done' is the terminal 'ready to review' state — there is no
    'review' status; the mockup's UI-only gate, now enforced server-side). Serialized at the
    runner."""
    project = api.get_project_or_404(request, project_id)
    stream = api.get_stream_or_404(request, project, stream_id)
    stream_tickets = DevToolsTicket.objects.filter(stream=stream)
    total = stream_tickets.count()
    if total == 0:
        raise HttpError(409, 'This workstream has no tickets to ship.')
    if stream_tickets.exclude(status='done').exists():
        raise HttpError(409, 'This workstream has tickets that are not done yet.')
    # FB-27/FB-30: the behind-gate exists because shipping a varic-minted branch is a
    # fast-forward of the target onto it, which is only correct when the stream already contains
    # the target's tip. A user-owned branch delivers by PULL REQUEST instead, and a PR against a
    # target that has moved on is normal — GitHub shows the merge state. Requiring a Sync first
    # would put a merge commit on someone's branch purely to satisfy a gate that no longer
    # applies to how this stream delivers.
    if stream.behind_count > 0 and not stream.user_owned_branch:
        target = stream.target_branch or project.default_branch
        raise HttpError(409, f'This workstream is behind {target} — Sync it before shipping.')
    if stream.merge_state in (RunSession.MergeState.SYNCING, RunSession.MergeState.SHIPPING):
        raise HttpError(409, 'A merge operation is already in progress for this workstream')
    stream.merge_state = RunSession.MergeState.SHIPPING
    stream.merge_lease_expires_at = None
    stream.save(update_fields=['merge_state', 'merge_lease_expires_at'])
    return api._stream_to_out(stream)


@router.post('/streams/{stream_id}/resolve-conflict/', response=StreamOut)
def resolve_conflict(request, stream_id: int, payload: ResolveConflictRequest, project_id: int):
    """Record the user's plain-language conflict choice and re-queue the sync so the runner
    re-resolves deterministically with that choice."""
    project = api.get_project_or_404(request, project_id)
    stream = api.get_stream_or_404(request, project, stream_id)
    if stream.merge_state != RunSession.MergeState.CONFLICT:
        raise HttpError(409, 'This workstream has no pending conflict')
    stream.conflict_choice = (payload.choice or '').strip()
    stream.merge_state = RunSession.MergeState.SYNCING
    stream.merge_lease_expires_at = None
    stream.save(update_fields=['conflict_choice', 'merge_state', 'merge_lease_expires_at'])
    return api._stream_to_out(stream)


# ── Stream changes (the Changes pane) ────────────────────────────────────────
# One GitHub compare call feeds BOTH endpoints: compare returns every file's patch
# inline, so a naive per-file endpoint would re-fetch the whole diff N times and eat
# the rate limit. Cached 5 min in-process (same shape as _repo_tree_cache above);
# `?refresh=true` on the summary bypasses it. No Django cache framework is configured
# and this is not the change that introduces one.
_stream_compare_cache: dict = {}  # (project_id, base, head) -> (fetched_at_epoch, compare_json)


# 300 files matches GitHub compare's OWN file cap, so there is exactly one truncation
# story instead of two disagreeing ones. 400k chars is the per-file patch cap — big
# enough that no human-authored file hits it, small enough to not wedge a browser.
# (Deliberately NOT the fix_diff gate's 3000/50: those exist only because that payload
# is stored as JSON on a run row.)
_CHANGES_FILE_CAP = 300


_PATCH_CHAR_CAP = 400_000

_STALE_HEAD = (
    'This workstream changed while you were looking at it. Reload the changes to see '
    'the current version.'
)


def _local_file_patch(project, base, head, path, head_sha):
    """`stream_change_file` for a project that runs here: the same answers, from the folder."""
    try:
        got = local_changes.file_patch(project, base, head, path)
    except local_changes.Unavailable as exc:
        raise HttpError(502, str(exc))
    if head_sha and head_sha != got['head_sha']:
        return 409, StaleHeadOut(head_sha=got['head_sha'], detail=_STALE_HEAD)
    if not got['patch']:
        raise HttpError(404, "That file is not part of this workstream's changes.")
    if '\n@@' not in got['patch']:
        raise HttpError(404, 'There is no readable diff for this file — it is binary.')
    return FilePatchOut(path=path, **got)


def _stream_compare(project, base: str, head: str, refresh: bool = False) -> dict:
    """GitHub's three-dot compare for base...head, cached 5 min. Raises GitHubAccessError
    (already written as user-facing remedy copy) — callers surface it as `detail`."""
    import time

    from agentbuilder.api_workflow import (
        _github_token,  # lazy: api_workflow imports devtools.models
    )
    from agentbuilder.integrations.github import GitHubClient

    key = (project.id, base, head)
    hit = api._stream_compare_cache.get(key)
    if not refresh and hit and (time.time() - hit[0]) < 300:
        return hit[1]
    data = GitHubClient(_github_token(project)).compare(repo_path(project.github_repo), base, head)
    api._stream_compare_cache[key] = (time.time(), data)
    return data


@router.get('/streams/{stream_id}/changes/', response=StreamChangesOut)
def stream_changes(request, stream_id: int, project_id: int, refresh: bool = False):
    """What this stream has changed: the file list + line counts, no patch bodies.

    Diff direction: head = the stream's WORK branch (`stream.base_branch` — the field name
    lies, see stream_diff.refs), base = its target branch or the project default.

    Never 500s on a GitHub problem: an unreachable repo, a missing sign-in or a rate limit
    come back as state='unavailable' with GitHub's own remedy copy in `detail`, because a
    read-only pane that says why it is empty beats one that throws."""
    project = api.get_project_or_404(request, project_id)
    stream = api.get_stream_or_404(request, project, stream_id)
    return StreamChangesOut(**stream_diff.summary(project, stream, refresh))


@router.get('/streams/{stream_id}/changes/file/', response={200: FilePatchOut, 409: StaleHeadOut})
def stream_change_file(request, stream_id: int, path: str, project_id: int, head_sha: str = ''):
    """One file's unified-diff patch, served from the same cached compare as the summary.

    `path` is a QUERY param, not a path segment — file paths contain slashes.

    `head_sha` is the stamp the summary handed out. If the stream has moved since, this
    409s with the new sha instead of serving a patch from a head the caller never saw."""
    project = api.get_project_or_404(request, project_id)
    stream = api.get_stream_or_404(request, project, stream_id)
    base, head = stream_diff.refs(stream, project)
    if local_box.runs_here(project):
        return _local_file_patch(project, base, head, path, head_sha)
    from agentbuilder.integrations.github import GitHubError

    try:
        data = _stream_compare(project, base, head)
    except (HttpError, GitHubError) as exc:
        # 502, NOT the underlying status: a credential refusal is a 409, and 409 is already
        # spoken for here as "your head sha is stale, reload" — a client that reloads on 409
        # would spin forever. The summary endpoint is where a credential problem gets
        # explained in plain language; this endpoint only ever fills a row that endpoint listed.
        raise HttpError(502, str(exc))

    current = stream_diff.compare_head_sha(data)
    if head_sha and head_sha != current:
        return 409, StaleHeadOut(head_sha=current, detail=_STALE_HEAD)

    match = next((f for f in (data.get('files') or []) if f.get('filename') == path), None)
    if match is None:
        raise HttpError(404, "That file is not part of this workstream's changes.")
    patch = match.get('patch') or ''
    if not patch:
        raise HttpError(
            404,
            'There is no readable diff for this file — it is binary or '
            'too large for GitHub to render.',
        )
    patch, truncated = stream_diff.capped(patch)
    return FilePatchOut(path=path, patch=patch, truncated=truncated, head_sha=current)
