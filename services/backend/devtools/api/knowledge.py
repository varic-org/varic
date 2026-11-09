"""Knowledge base v1 and the reasoningbank toggle.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from ninja.errors import HttpError

from .. import api
from ..knowledge import (
    BLANK_TEXT_MESSAGE,
    CAP_MESSAGE,
    CAP_MESSAGE_RESTORE,
    KB_MAX_ENTRIES,
    KB_MAX_INJECT_CHARS,
    LONG_TEXT_MESSAGE,
    NOT_FOUND_MESSAGE,
    TEXT_MAX_CHARS,
    cap_reached,
    live_entry_count,
    normalize_entry_text,
    project_knowledge_block,
)
from ..models import Project, ProjectKnowledge, ProjectSettingChange
from ..schemas import (
    KnowledgeCreate,
    KnowledgeLimitsOut,
    KnowledgeOut,
    KnowledgePatch,
    KnowledgeReorder,
    ProjectOut,
    ReasoningBankModeIn,
    ReasoningBankStatsOut,
)

router = api.router


@router.patch('/projects/{project_id}/reasoningbank-mode/', response=ProjectOut)
def set_reasoningbank_mode(request, project_id: int, data: ReasoningBankModeIn):
    """Owner-authed: set the per-project ReasoningBank mode (off|shadow|on) and record an
    audit row (old→new, changed_by). The recall/capture/inject behavior for a given run is
    resolved at claim time by Project.effective_reasoningbank_mode() — a mode change here
    affects only the NEXT claim, never an in-flight run (snapshotted on Run)."""
    project = api.get_owned_project_or_404(request, project_id)
    if data.mode not in Project.ReasoningBankMode.values:
        raise HttpError(400, f'Invalid reasoningbank_mode: {data.mode}')
    old = project.reasoningbank_mode
    if data.mode != old:
        ProjectSettingChange.objects.create(
            project=project,
            field='reasoningbank_mode',
            old_value=old,
            new_value=data.mode,
            changed_by=request.user,
        )
        project.reasoningbank_mode = data.mode
        project.save(update_fields=['reasoningbank_mode'])
    return api._project_out(project, request.user)


@router.get('/projects/{project_id}/reasoningbank/stats/', response=ReasoningBankStatsOut)
def reasoningbank_stats(request, project_id: int):
    """Owner-authed memory-health aggregates for the ReasoningBank insights panel."""
    from ..lessons import project_stats

    project = api.get_project_or_404(request, project_id)
    return ReasoningBankStatsOut(mode=project.reasoningbank_mode, **project_stats(project))


# ── Knowledge base v1 — per-project product intent (§2.4) ────────────────────
# Owner-authed: the KB is maintainer-only knowledge (D5), so it uses the same owner-only
# lookup as credentials/destructive settings rather than the workspace-wide reader.


def _knowledge_out(row) -> KnowledgeOut:
    return KnowledgeOut(
        id=row.id,
        text=row.text,
        status=row.status,
        position=row.position,
    )


@router.get('/projects/{project_id}/knowledge/', response=list[KnowledgeOut])
def list_knowledge(request, project_id: int, include_retired: bool = False):
    """The project's product-intent entries in their authored order. Retired entries are hidden
    unless asked for — they inject nothing, so the default list is the live KB."""
    project = api.get_owned_project_or_404(request, project_id)
    qs = ProjectKnowledge.objects.filter(project=project)
    if not include_retired:
        qs = qs.exclude(status=ProjectKnowledge.Status.RETIRED)
    return [_knowledge_out(r) for r in qs.order_by('position', 'id')]


@router.get('/projects/{project_id}/knowledge/limits/', response=KnowledgeLimitsOut)
def knowledge_limits(request, project_id: int):
    """The caps and the project's current usage, served from the SAME constants the
    renderer enforces. The SPA's meter ("23/30 · ~800 tokens") would otherwise mirror
    30/4800 as its own literals and start lying silently the day a constant moves —
    a cap meter that disagrees with the cap is worse than no meter.

    `used_chars` is the REAL rendered length, not an estimate: it is the exact string the
    three injection surfaces would send right now."""
    project = api.get_owned_project_or_404(request, project_id)
    block, _ids = project_knowledge_block(project)
    return KnowledgeLimitsOut(
        max_entries=KB_MAX_ENTRIES,
        max_inject_chars=KB_MAX_INJECT_CHARS,
        text_max_chars=TEXT_MAX_CHARS,
        used_entries=live_entry_count(project),
        used_chars=len(block),
    )


@router.post('/projects/{project_id}/knowledge/', response=KnowledgeOut)
def create_knowledge(request, project_id: int, payload: KnowledgeCreate):
    """Add one product-intent entry (v1: maintainer-typed ⇒ blessed at create, D6).

    The cap is enforced HERE, not in the UI, and it refuses rather than dropping: an
    unbounded curated context surface is precisely what verticals turned into."""
    project = api.get_owned_project_or_404(request, project_id)
    # Normalised BEFORE the blank and length checks: normalisation can only shorten, and the
    # length that matters is the one that gets stored. An entry is one line in the prompt —
    # a pasted newline followed by '- ' would otherwise fabricate a second maintainer-blessed
    # intent nobody wrote. The browser flattens at paste/blur so the author sees it; this is
    # the backstop for the desktop stack and any direct API client.
    text = normalize_entry_text(payload.text)
    # Every 400 on this surface reads its wording from knowledge_core, so the desktop and
    # the web explain the same rule with the same words — anyone who hits a limit on
    # both must not read two explanations of one rule. Spelling them inline here left the
    # parity resting on a test that asserted string literals: a tripwire, not a mechanism.
    if not text:
        raise HttpError(400, BLANK_TEXT_MESSAGE)
    if len(text) > TEXT_MAX_CHARS:
        raise HttpError(400, LONG_TEXT_MESSAGE)
    if cap_reached(live_entry_count(project)):
        raise HttpError(400, CAP_MESSAGE)
    last = (
        ProjectKnowledge.objects.filter(project=project)
        .order_by('-position')
        .values_list('position', flat=True)
        .first()
    )
    row = ProjectKnowledge.objects.create(
        project=project,
        owner=request.user,
        text=text,
        status=ProjectKnowledge.Status.BLESSED,
        position=(last + 1) if last is not None else 0,
    )
    api.logger.info(
        '[knowledge] created project=%s entry=%s actor=%s', project.id, row.id, request.user.id
    )
    return _knowledge_out(row)


@router.patch('/projects/{project_id}/knowledge/{int:entry_id}/', response=KnowledgeOut)
def patch_knowledge(request, project_id: int, entry_id: int, payload: KnowledgePatch):
    """Edit an entry's text, retire/restore it, or move it. Restoring a retired entry
    re-checks the cap — otherwise retire+add+restore walks straight past the ceiling."""
    project = api.get_owned_project_or_404(request, project_id)
    row = ProjectKnowledge.objects.filter(project=project, id=entry_id).first()
    if row is None:
        raise HttpError(404, NOT_FOUND_MESSAGE)
    fields = []
    if payload.text is not None:
        # Same position as create: normalise, then check blank, then check length.
        text = normalize_entry_text(payload.text)
        if not text:
            raise HttpError(400, BLANK_TEXT_MESSAGE)
        if len(text) > TEXT_MAX_CHARS:
            raise HttpError(400, LONG_TEXT_MESSAGE)
        row.text = text
        fields.append('text')
    if payload.status is not None:
        if payload.status not in ProjectKnowledge.Status.values:
            raise HttpError(400, f'Invalid status: {payload.status}')
        reviving = (
            row.status == ProjectKnowledge.Status.RETIRED
            and payload.status != ProjectKnowledge.Status.RETIRED
        )
        # CAP_MESSAGE_RESTORE, not CAP_MESSAGE: the action being refused is a restore, and
        # local already says "before restoring another" here (orchestrator/knowledge.py:206).
        # This is the ONE wording that actually differed between the stacks — the shared
        # constant existed precisely for it, and cloud was the side that had not adopted it.
        if reviving and cap_reached(live_entry_count(project)):
            raise HttpError(400, CAP_MESSAGE_RESTORE)
        row.status = payload.status
        fields.append('status')
    if payload.position is not None:
        row.position = max(0, payload.position)
        fields.append('position')
    if fields:
        row.save(update_fields=fields + ['updated_at'])
    return _knowledge_out(row)


@router.post('/projects/{project_id}/knowledge/reorder/', response=list[KnowledgeOut])
def reorder_knowledge(request, project_id: int, payload: KnowledgeReorder):
    """Renumber entries to the given id order. Ids not belonging to this project are
    ignored; entries the payload omits keep their relative order after the listed ones."""
    project = api.get_owned_project_or_404(request, project_id)
    rows = {r.id: r for r in ProjectKnowledge.objects.filter(project=project)}
    ordered = [rows[i] for i in payload.ids if i in rows]
    ordered += [
        r
        for r in sorted(rows.values(), key=lambda r: (r.position, r.id))
        if r.id not in {o.id for o in ordered}
    ]
    for pos, row in enumerate(ordered):
        row.position = pos
    ProjectKnowledge.objects.bulk_update(ordered, ['position'])
    return [_knowledge_out(r) for r in ordered]


@router.delete('/projects/{project_id}/knowledge/{int:entry_id}/', response=dict)
def delete_knowledge(request, project_id: int, entry_id: int):
    project = api.get_owned_project_or_404(request, project_id)
    deleted, _ = ProjectKnowledge.objects.filter(project=project, id=entry_id).delete()
    if not deleted:
        raise HttpError(404, NOT_FOUND_MESSAGE)
    api.logger.info(
        '[knowledge] deleted project=%s entry=%s actor=%s', project.id, entry_id, request.user.id
    )
    return {'deleted': True}
