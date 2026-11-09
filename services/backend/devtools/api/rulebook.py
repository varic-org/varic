"""Owner-facing codebase rulebook: menu, editing, rescan, staleness.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from ninja.errors import HttpError

from .. import api, local_box
from ..models import ProjectRulebook
from ..rulebook import render_and_cache
from ..schemas import RulebookOut, RulebookUserPatch

router = api.router


def _rulebook_out(rb) -> RulebookOut:
    """Build the owner view-model from a ProjectRulebook (or None → empty rulebook)."""
    if rb is None:
        return RulebookOut(
            system_md='', user_md='', export_cache='', export_hash='', scan_state='none'
        )

    return RulebookOut(
        system_md=rb.system_md,
        user_md=rb.user_md,
        export_cache=rb.export_cache or '',
        export_hash=rb.export_hash or '',
        scan_state=rb.scan_state,
        scan_status=api._rulebook_scan_status_label(rb),
        pending_stale=api._rulebook_pending_stale(rb),
        scan_error=(rb.scan_error or '').strip(),
    )


def _assert_rulebook_editable(rb) -> None:
    """Read-only-during-scan (§6.1): block any mutation while a scan is regenerating the
    inferred layer. Auto-unlocks the moment state leaves 'scanning' (lease-guaranteed)."""
    if rb.scan_state == 'scanning':
        raise HttpError(409, 'Rulebook is read-only while a scan is in progress.')


def _get_rulebook_or_404(project):
    rb = ProjectRulebook.objects.filter(project=project).first()
    if rb is None:
        raise HttpError(404, 'This project has no codebase rulebook.')
    return rb


@router.get('/projects/{project_id}/rulebook/', response=RulebookOut)
def get_rulebook(request, project_id: int):
    """Owner view-model for the Codebase Rulebook (system_md, user_md, export_cache, export_hash)."""
    project = api.get_project_or_404(request, project_id)
    rb = ProjectRulebook.objects.filter(project=project).first()
    return _rulebook_out(rb)


@router.post('/projects/{project_id}/rulebook/rescan/', response=RulebookOut)
def rescan_rulebook(request, project_id: int):
    """M4 'Regenerate codebase rulebook' trigger (mirrors retry_runner — declarative only).
    Gate: creds valid AND (scan_state in (ready,failed) OR a pending nothing can claim) AND
    not scanning. Sets scan_state to 'pending' + clears scan_error; the runner's next-scan
    poll claims it. Single-flight: a rescan while already scanning is a 409 no-op.

    A STALE pending is admitted because it is the wedge's only escape. Projects 45 and 47 sat
    at pending with no RunnerToken row, unclaimable and unsweepable — and this gate answered
    'not ready to regenerate yet', which left the owner with no action at all. A pending with
    a LIVE runner is genuinely queued and still 409s: re-queueing a queued scan is a no-op
    dressed as progress."""
    project = api.get_owned_project_or_404(request, project_id)
    rb = _get_rulebook_or_404(project)
    if rb.scan_state == 'scanning':
        raise HttpError(409, 'A scan is already in progress.')
    if local_box.runs_here(project) and not project.rulebook_enabled:
        # `next_scan` claims nothing while the rulebook is off: accepting this left it
        # "Queued" for good.
        raise HttpError(
            409,
            'The rulebook is turned off for this project. Turn it on in the project’s '
            'settings, then regenerate it.',
        )
    if rb.scan_state not in ('ready', 'failed') and not api._rulebook_pending_stale(rb):
        raise HttpError(409, 'Rulebook is not ready to regenerate yet.')
    if not api.scan_claimable(project):
        # No AI chosen is its own sentence; "connect" only when an AI is chosen and unpaid.
        raise HttpError(
            409,
            api._scan_refusal(project)
            or (
                'Connect the model this project uses before regenerating the rulebook.'
                if local_box.runs_here(project)
                else 'Valid GitHub access is required to regenerate the rulebook.'
            ),
        )
    rb.scan_state = 'pending'
    rb.scan_error = ''
    rb.save(update_fields=['scan_state', 'scan_error'])
    api.logger.info('[rulebook] rescan.triggered project=%s actor=%s', project.id, request.user.id)
    return _rulebook_out(rb)


@router.patch('/projects/{project_id}/rulebook/user/', response=RulebookOut)
def patch_rulebook_user(request, project_id: int, payload: RulebookUserPatch):
    """Update the user-editable portion of the rulebook. Accepts full user_md string,
    saves it to ProjectRulebook.user_md, calls render_and_cache(), and returns the
    updated rulebook object. Never touches system_md."""
    project = api.get_owned_project_or_404(request, project_id)
    rb = _get_rulebook_or_404(project)
    _assert_rulebook_editable(rb)
    rb.user_md = payload.user_md
    rb.save(update_fields=['user_md'])
    render_and_cache(rb)
    api.logger.info('[rulebook] user_md.updated project=%s actor=%s', project.id, request.user.id)
    return _rulebook_out(rb)
