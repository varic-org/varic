"""A project's rules: read, edit and rescan its rules.md.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from ninja.errors import HttpError

from .. import ai_model, api, local_box, rules_file
from ..models import ProjectRulebook
from ..schemas import RulebookOut, RulebookPatch

router = api.router


def _rulebook_out(project, rb) -> RulebookOut:
    """The Rules page's view of a project (rb None: never scanned)."""
    text = rules_file.read(project.id)
    if rb is None:
        return RulebookOut(text=text, limit=rules_file.LIMIT, scan_state='none')
    return RulebookOut(
        text=text,
        limit=rules_file.LIMIT,
        scan_state=rb.scan_state,
        scan_status=api._rulebook_scan_status_label(rb),
        pending_stale=api._rulebook_pending_stale(rb),
        scan_error=(rb.scan_error or '').strip(),
    )


def _assert_rulebook_editable(rb) -> None:
    """No edit while a scan is about to replace the file."""
    if rb.scan_state == 'scanning':
        raise HttpError(409, 'Rulebook is read-only while a scan is in progress.')


def _get_rulebook_or_404(project):
    rb = ProjectRulebook.objects.filter(project=project).first()
    if rb is None:
        raise HttpError(404, 'This project has no codebase rulebook.')
    return rb


@router.get('/projects/{project_id}/rulebook/', response=RulebookOut)
def get_rulebook(request, project_id: int):
    project = api.get_project_or_404(request, project_id)
    return _rulebook_out(project, ProjectRulebook.objects.filter(project=project).first())


@router.post('/projects/{project_id}/rulebook/rescan/', response=RulebookOut)
def rescan_rulebook(request, project_id: int):
    """'Regenerate codebase rulebook': the rulebook goes to `pending` and its scan unit onto
    the queue. Admitted from `ready` or `failed`, and from a `pending` with no unit queued
    (`_rulebook_pending_stale`); a scan already queued or running is a 409, as is a project
    whose rulebook is off or whose scan has nothing to run on."""
    from .. import rulebook_scan

    project = api.get_owned_project_or_404(request, project_id)
    rb = _get_rulebook_or_404(project)
    if rb.scan_state == 'scanning':
        raise HttpError(409, 'A scan is already in progress.')
    if not project.rulebook_enabled:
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
            ai_model.scan_refusal(project)
            or (
                'Connect the model this project uses before regenerating the rulebook.'
                if local_box.runs_here(project)
                else 'Valid GitHub access is required to regenerate the rulebook.'
            ),
        )
    rb.scan_state = 'pending'
    rb.scan_error = ''
    rb.save(update_fields=['scan_state', 'scan_error'])
    rulebook_scan.queue(project)
    api.logger.info('[rulebook] rescan.triggered project=%s actor=%s', project.id, request.user.id)
    return _rulebook_out(project, rb)


@router.patch('/projects/{project_id}/rulebook/', response=RulebookOut)
def patch_rulebook(request, project_id: int, payload: RulebookPatch):
    """Replace the project's rules.md with the text given."""
    project = api.get_owned_project_or_404(request, project_id)
    rb = _get_rulebook_or_404(project)
    _assert_rulebook_editable(rb)
    if long := rules_file.too_long(payload.text):
        raise HttpError(400, long)
    rules_file.write(project.id, payload.text)
    api.logger.info('[rulebook] rules.updated project=%s actor=%s', project.id, request.user.id)
    return _rulebook_out(project, rb)
