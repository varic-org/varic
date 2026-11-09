"""The plan pane: get, update, restore.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from ninja.errors import HttpError

from .. import api, conversation_access
from ..models import DevToolsMessage, DevToolsPlan
from ..schemas import PlanOut, PlanUpdateRequest

router = api.router


# ── Plans (chat modes v1 §5–§7) — the pane's three routes ────────────────────
#
# Twins of the local plane's `/plans/…` routes (services/orchestrator/web.py), answering
# the SAME payload shape under the SAME field names, because ONE frontend pane serves both
# planes. The two differences are stated where they live: `path`/`degraded` are constants
# here (row-canonical, §6), and PUT is guarded by an integer revision rather than a byte
# comparison, because the second writer on this plane is another PERSON.
#
# WORKSPACE-authed, not owner-only. A plan is a CHAT artifact — it is created by, keyed to,
# and read alongside a conversation, and §8 puts one plan in front of the whole team. Anyone
# who can open the conversation can open its plan; that is why the 409 has to NAME who saved
# last, and why `get_owned_project_or_404` (the KB's owner-only lookup) would be the wrong
# gate: it would hand teammates a 404 for a document the product tells them they share.
# Its CHAT decides (R560): read by whoever may read the conversation, saved by its author.


def _plan_or_404(request, project_id: int, message_id: str, write=False):
    """The plan, if the caller may read its chat (R560) -- and with `write`, change it."""
    project = api.get_project_or_404(request, project_id)
    from .. import plans as plans_mod

    plan = plans_mod.read_plan(project, message_id)
    if plan is None:
        raise HttpError(404, 'Plan not found')
    try:
        conversation_access.conversation_or_404(
            request.user, plan.conversation_id, project=project, write=write
        )
    except HttpError as exc:
        if exc.status_code == 404:
            raise HttpError(404, 'Plan not found') from None
        raise
    return project, plan


@router.get('/plans/{message_id}/', response=PlanOut)
def get_plan(request, message_id: str, project_id: int):
    """The plan pane's read. Keyed by the assistant message that produced the plan — the
    same id the done frame carries and the transcript card holds, so the pane needs no
    second lookup table."""
    from .. import plans as plans_mod

    _project, plan = _plan_or_404(request, project_id, message_id)
    return PlanOut(**plans_mod.plan_payload(plan))


@router.put('/plans/{message_id}/', response={200: PlanOut, 409: dict})
def update_plan(request, message_id: str, data: PlanUpdateRequest, project_id: int):
    """The pane's Save (§5/§6) — the plan is an always-edit document and this is the
    approval gesture that persists it.

    THE CLOUD CONFLICT CONTRACT. One plan row serves the whole team on web and on every
    desktop, so the writer this guards against is a PERSON, not another window. A
    `base_revision` that is not the row's current revision means someone else saved in
    between: **409**, whose body carries the current `{content, revision, updated_by, …}` so
    the pane can say "Plan changed by X — reload" and rehydrate from this very response
    instead of making a second request to discover what it lost to.

    **There is no force flag, and adding one would be a mistake.** "Save mine anyway" is
    authority nobody granted — the teammate whose paragraph vanishes never consented, and
    the app cannot tell a deliberate override from a user who clicked past a dialog. The fix
    for every conflict here is the same reload, which is exactly why the 409 ships the bytes
    to reload from.

    A plan whose `built_at` is set is still editable ON PURPOSE — see plans.write_plan."""
    from .. import plans as plans_mod

    project, _plan = _plan_or_404(request, project_id, message_id, write=True)
    try:
        plan = plans_mod.write_plan(
            project, message_id, data.content, base_revision=data.base_revision, user=request.user
        )
    except DevToolsPlan.DoesNotExist:
        raise HttpError(404, 'Plan not found')
    except plans_mod.PlanConflict as exc:
        who = exc.current.get('updated_by') or ''
        # RETURNED, not raised: ninja's HttpError stringifies its message, and this body has
        # to survive as JSON. The `detail` wrapper is not decoration — it is what the LOCAL
        # plane's HTTPException produces, and one pane parses both planes' conflicts.
        return 409, {
            'detail': {
                'error': (
                    f'Plan changed by {who} — reload it before saving again.'
                    if who
                    else 'This plan was saved somewhere else — reload it before saving again.'
                ),
                'reason': exc.reason,
                'plan': exc.current,
            }
        }
    return 200, PlanOut(**plans_mod.plan_payload(plan))


@router.post('/plans/{message_id}/restore/', response=PlanOut)
def restore_plan(request, message_id: str, project_id: int):
    """Restore original (§5): hand back the MODEL'S ORIGINAL BYTES.

    This is free undo, and it is free because the fold substitutes rather than rewrites —
    the immutable copy is still sitting in the assistant message this plan came from, so
    there is nothing to keep a history of. `plan_body` strips the metadata fence exactly as
    creation did, so what comes back is byte-for-byte what was first materialized.

    **It does NOT persist** (§5, R140 — the local plane was corrected to this). It returns
    the original bytes at the UNCHANGED revision and the pane treats them as unsaved edits,
    so Save stays the single gesture that commits anything. A restore that silently
    persisted would be the one edit in the product a user could not back out of by walking
    away, and on THIS plane it would also be a write against a document a teammate might be
    editing — a conflict manufactured by an undo button. Discarding the restore is now just
    closing the pane.

    422 when there is no original to restore — the message is gone, or it carries no plan
    fence at all: refusing by name beats writing the whole raw message — fence, prose and
    all — into a document the user believes is their plan.

    NOT when the fence fails to PARSE. Restore needs the fence's BODY, and `plan_body`
    returns that whether or not the payload decodes; the title is never read here. Gating
    on a successful parse meant that tightening the parser (titles are strings now) took
    restore away from rows the OLD parser had already written — the user told their plan
    was gone while the row and the message both still existed. The line is fence PRESENCE.
    (PR #451 review 6/7 — this docstring outlived the rule it described by one round.)"""
    import plans_core

    from .. import plans as plans_mod

    project, plan = _plan_or_404(request, project_id, message_id)
    msg = DevToolsMessage.objects.filter(id=message_id, conversation__project=project).first()
    source = (msg.content if msg is not None else '') or ''
    # THE CLOUD TWIN of the same fix — restore needs the BODY, not a valid title. See
    # `web.py`'s copy for the reasoning: gating on `parse_plan_fence` refused a row that
    # exists and has a document, and became reachable when the parser was tightened to
    # string-only titles. Fixed on BOTH planes in the same commit, because fixing one plane
    # and not its twin is the defect this PR has spent six rounds on. (PR #451 review 6)
    _meta, reason = plans_core.parse_plan_fence(source)
    original = plans_core.plan_body(source)
    # See web.py's twin: 'absent' is the only reason that means nothing is here to restore.
    if reason == 'absent' or not original.strip():
        raise HttpError(
            422, "The original plan isn't in this conversation any more — nothing to restore from."
        )
    return PlanOut(**{**plans_mod.plan_payload(plan), 'content': original})
