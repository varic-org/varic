"""Claiming the origin→project map from the WEB APP (CHROME_EXTENSION_ARCHITECTURE.md §2.1).

WHY THIS FILE EXISTS AT ALL. `ProjectSiteOrigin` is the authorization boundary that
selects which project an extension build is filed against, and until this module landed
NOTHING in the repo could create one — no route, no UI, admin only. So
`POST /api/devtools/extension/builds/` resolved no origin and returned 404 for every real
user. The feature was unreachable, not broken.

SESSION AUTH HERE — AND, SINCE 2026-09-04, NOT ONLY HERE. This module's routes are
still `SessionAuth`: `router` is api.py's `Router(auth=devtools_auth)` and the bearer
token cannot reach them. What changed is that claiming is no longer session-ONLY. The
panel now claims through `api_extension_projects.attach_site_origin`, on the extension
token, because the old flow's cost was paid on every single connect: the designer was
thrown out of the browser they were working in, into the web app, to retype an origin
the extension already knew.

The superseded rule read "claiming a domain is a workspace-administration act performed
by a signed-in human in the web app; it is emphatically not something the browser
extension may do on its own." Its worry was real and is unchanged — a token that can
bind a public domain globally is a token that can do damage — so the reversal is
NARROW, and the narrowing is the whole argument:

  * The token may CLAIM. That is additive and conflict-guarded: the unique constraints
    mean a claim can only ever take a FREE origin, and a taken one 409s.
  * The token may NOT RELEASE. `release_site_origin` below stays session-only, as does
    the per-project list. Releasing is the destructive half and the half that enables a
    steal (release-then-claim); moving an origin between projects still requires a
    signed-in human in the web app.
  * `Project.access_q(user)` is what actually protects the boundary, and it is
    identical on both routes. Neither auth class widens which projects exist for a
    caller.

So the administration act that stayed administration is RELEASE, not claim.

`router` IS api.py's router, so importing this module registers the routes; api.py
imports the split modules last and that import order is the route-registration order.

The claim itself lives in `origin_claim.py`, a leaf, because two routes now perform it
and the reap/savepoint/409 discipline must not exist twice.
"""

from ninja.errors import HttpError

from .. import api, origin_claim
from ..models import Project, ProjectSiteOrigin
from ..schemas import SiteOriginCreate, SiteOriginOut

router = api.router


def _out(row: ProjectSiteOrigin) -> SiteOriginOut:
    return SiteOriginOut(
        id=row.id,
        origin=row.origin,
        default_branch=row.default_branch,
        verified_at=row.verified_at.isoformat() if row.verified_at else None,
        created_at=row.created_at.isoformat(),
    )


@router.get('/projects/{project_id}/site-origins/', response=list[SiteOriginOut])
def list_site_origins(request, project_id: int):
    """The origins this project answers extension builds for."""
    project = api.get_project_or_404(request, project_id)
    return [_out(row) for row in project.site_origins.order_by('origin')]


@router.post('/projects/{project_id}/site-origins/', response={201: SiteOriginOut})
def claim_site_origin(request, project_id: int, payload: SiteOriginCreate):
    """Claim an origin for this project.

    `get_project_or_404` is `Project.access_q(...).distinct().get()` — 404 and never 403
    on a miss, api.py's house rule: a 403 would confirm that project id exists and which
    workspace it is in, so tenant boundaries stay opaque.

    Unlike the panel's claim, this one accepts a `default_branch`: a human filling in a
    form has a reason to set one, and the field's blank default still means "follow the
    project".
    """
    project = api.get_project_or_404(request, project_id)
    try:
        row = origin_claim.claim(project, payload.origin, payload.default_branch, request.user)
    except origin_claim.OriginTaken as taken:
        # The bare sentence, exactly as this route has always returned it. The holder
        # flag `taken.mine` carries is for the panel, which draws or omits a recovery
        # control on it; this form already knows which project it is submitting for.
        raise HttpError(409, taken.detail)
    return 201, _out(row)


@router.delete('/site-origins/{origin_id}/', response={204: None})
def release_site_origin(request, origin_id: int):
    """Release a claim, freeing the origin for anyone to claim again.

    SESSION AUTH ONLY, and that is now load-bearing rather than incidental — see this
    module's docstring. Claiming moved to the extension token; releasing deliberately
    did not, because release-then-claim is how an origin gets taken from a project, and
    a stolen 90-day bearer token should not be able to complete that pair.

    NOT nested under the project: the id is already globally unique and the access check
    is the same either way, so a nested path would only add a second thing to get wrong.
    The explicit `deleted_at__isnull=True` is the same belt-and-braces `resolve_origin`
    carries — access_q has a soft-delete clause, but this reaches the project through a
    joined row and project.py is precise that bypass paths carry their own guard.
    """
    row = (
        ProjectSiteOrigin.objects.filter(
            Project.access_q(request.user, 'project__'),
            project__deleted_at__isnull=True,
            id=origin_id,
        )
        .distinct()
        .first()
    )
    if row is None:
        raise HttpError(404, 'No such site origin.')
    row.delete()
    return 204, None
