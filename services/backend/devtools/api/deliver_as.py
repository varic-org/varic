"""Push under a different name: GitHub refused a workstream's branch NAME (a pre-receive hook
or a ruleset that wants `feat/UF-1234-…`), so "Retry delivery" can only be refused again.

`router` IS api.py's router, so the routes register on import.

The person types the name GitHub will accept; the runner pushes the same commits under it
and opens the pull request from it (`deliver` merge-op with `deliver_as`). On success the
workstream takes the name and stays Varic's: later tickets push there. Optionally the
naming pattern the name implies is saved for future workstreams -- only once the push has
succeeded, never on a refusal.
"""

import re

from ninja.errors import HttpError

from .. import api, branch_naming, branch_naming_preview, issue_key_rule, issue_keys
from ..branch_naming import InvalidTemplateError
from ..models import RunJob, RunSession
from ..schemas import DeliverAsCheckOut, DeliverAsIn, TicketRow
from . import core_projects as api_core_projects
from . import delivery

router = api.router

UNCHANGED = 'That’s the name GitHub just refused. Change it first.'
TAKEN_AGAIN = 'That name is already taken. Change it first.'
SAME = 'That’s already this Workstream’s name.'
LOOKS_MINTED = (
    '“{branch}” is shaped like the names Varic gives new Workstreams, so a later one could be '
    'given it too. Change the part that looks like a Workstream number (like “s12”).'
)
USER_OWNED = 'This Workstream works on a branch you chose, so Varic won’t rename it.'
WAIT_FOR_RUN = 'A ticket in this Workstream is running. Wait for it to finish, then try again.'
PATTERN_NOT_YOURS = 'Only a workspace admin can change the naming pattern. Push without it.'


def _values(stream) -> dict:
    return branch_naming.session_values(
        stream.name, f's{stream.id}', stream.created_at.date(), issue_keys.key_of(stream)
    )


def _taken(project, stream, branch: str) -> bool:
    """Another workstream has the name, had it, or is being pushed as it right now."""
    return api._branch_taken(project, branch) or (
        RunSession.objects.filter(
            project=project, merge_state=RunSession.MergeState.DELIVERING, deliver_as=branch
        )
        .exclude(id=stream.id)
        .exists()
    )


def _looks_minted(project, stream, branch: str) -> bool:
    """Could a later workstream be minted this name? This workstream's own number in it is
    no hazard: ids are never reused, and the name is this workstream's once it is taken."""
    template = issue_keys.naming(project).branch_template
    if not branch_naming.is_mintable_name(branch, template):
        return False
    own = re.compile(r'(?<![^/_.\-])' + re.escape(f's{stream.id}') + r'(?![^/_.\-])')
    return branch_naming.is_mintable_name(own.sub('own', branch), template)


def _refusal(project, stream, fact, branch: str):
    """Why `branch` can't be the workstream's new name, in the sentence the person reads,
    or None. The same refusals a workstream's own branch gets at creation."""
    why = branch_naming.ref_shape_error(branch)
    if why:
        return branch_naming.ref_refusal(branch, why)
    if branch == fact.tried_name:
        return TAKEN_AGAIN if fact.kind == 'name_taken' else UNCHANGED
    if branch == stream.base_branch:
        return SAME
    target = stream.target_branch or project.default_branch
    if branch == target:
        return (
            f'A Workstream can’t work on {branch} and open a pull request into {branch}. '
            f'Pick a different name.'
        )
    if _taken(project, stream, branch):
        return f'Another Workstream already uses “{branch}”.'
    if _looks_minted(project, stream, branch):
        return LOOKS_MINTED.format(branch=branch)
    return None


def _open_pr(stream):
    """The pull request this workstream already has, or None: a rename would open a second
    one beside it."""
    url = (
        RunJob.objects.filter(ticket__stream=stream)
        .exclude(pr_url='')
        .order_by('-id')
        .values_list('pr_url', flat=True)
        .first()
    )
    if not url:
        return None
    m = re.search(r'/pull/(\d+)', url)
    return f'#{m.group(1)}' if m else url


def _held(stream):
    """Why this workstream can't be renamed now, whatever the name, or None."""
    if stream.user_owned_branch:
        return USER_OWNED
    pr = _open_pr(stream)
    if pr:
        return (
            f'This Workstream already has pull request {pr} under the old name, so it can’t '
            f'be renamed.'
        )
    if RunJob.objects.filter(
        ticket__stream=stream, status__in=(RunJob.Status.QUEUED, RunJob.Status.RUNNING)
    ).exists():
        return WAIT_FOR_RUN
    return None


def _manages(request, project) -> bool:
    """Saving a naming pattern is a workspace setting: Workspace settings › Naming's rule."""
    return project.workspace_id in api_core_projects.admin_of(request.user)


def _fact(ticket):
    return delivery.run_facts([ticket])[ticket.id]


@router.post('/tickets/{ticket_id}/deliver-as/check/', response=DeliverAsCheckOut)
def check_deliver_as(request, ticket_id: str, project_id: int, payload: DeliverAsIn):
    """Is this name one the workstream can take, and what pattern does it imply? Writes
    nothing. `branch_template` None = suggest one from the name; a string = preview it."""
    project, ticket, stream = delivery.failed_delivery(request, ticket_id, project_id)
    branch = payload.branch.strip()
    detail = _held(stream) or _refusal(project, stream, _fact(ticket), branch)
    suggested = None
    template = payload.branch_template
    if template is None:
        template = suggested = branch_naming.derive_template(branch, _values(stream))
    return DeliverAsCheckOut(
        valid=detail is None,
        detail=detail,
        suggested_template=suggested,
        template_note=branch_naming.template_note(template) if template else None,
        template_preview=(
            branch_naming_preview.naming_preview(template)['branch'] if template else None
        ),
        can_save_pattern=_manages(request, project),
        suggested_rule=issue_key_rule.suggestion('branch_refused', branch) or None,
    )


@router.post('/tickets/{ticket_id}/deliver-as/', response=TicketRow)
def deliver_as(request, ticket_id: str, project_id: int, payload: DeliverAsIn):
    """Push the workstream's refused delivery under `branch`, and open its pull request
    from it. No model runs. `branch_template` is saved to the project if, and only if, that
    push lands (`delivery.settle`) -- and is only accepted from who may change it."""
    project, ticket, stream = delivery.failed_delivery(request, ticket_id, project_id)
    held = _held(stream)
    if held:
        raise HttpError(409, held)
    branch = payload.branch.strip()
    why = _refusal(project, stream, _fact(ticket), branch)
    if why:
        raise InvalidTemplateError(why, 'branch')
    template = (payload.branch_template or '').strip()
    if template and not _manages(request, project):
        raise HttpError(403, PATTERN_NOT_YOURS)
    template = branch_naming.validate_branch_template(template)
    delivery.queue(stream, branch, template)
    return api._ticket_to_row(ticket)
