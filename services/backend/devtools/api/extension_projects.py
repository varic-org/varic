"""The panel's project picker: list the caller's projects, attach the tab to one.

WHAT THIS REPLACES. Until now the extension's answer to "this site has no project" was
a link out: `chrome.tabs.create('<app>/open?tab=settings&section=siteorigins&origin=…')`,
which hands off to the desktop app so a human can retype, in a settings pane, an origin
the extension was already looking at. Two routes remove the round trip — one to show the
designer their projects, one to attach the tab they are on to the project they pick.

THE AUTH REVERSAL IS DELIBERATE AND NARROW; `api_extension_origins`'s docstring carries
the full argument and the rule it supersedes. In short: the token may CLAIM (additive,
and a taken origin 409s), it may NOT RELEASE, and `Project.access_q` — unchanged, and
identical to the session route's — is what actually decides which projects exist for
this caller.

BOTH ROUTES ARE SCOPED TO `request.auth.user`, NEVER `request.user`. Under
`ExtensionTokenAuth` the latter is `AnonymousUser`; an `access_q` built from it matches
nothing, so the list would come back empty and the conflict copy would blame a stranger
for the caller's own row. That is the one mistake this module is shaped to make hard.
"""

from ninja.errors import HttpError

from .. import api, origin_claim
from ..extension.auth import ExtensionTokenAuth
from ..models import Project
from ..schemas import (
    ExtensionOriginTakenOut,
    ExtensionProjectOut,
    ExtensionSiteOriginCreate,
    SiteOriginOut,
)

router = api.router


def _project_or_404(user, project_id: int) -> Project:
    """`api.get_project_or_404` reads `request.user` and so cannot serve a bearer route.

    Written out here rather than teaching that helper to check `request.auth` when
    `request.user` is anonymous: a lookup that picks its own caller is one bad
    truthiness check away from authorizing the wrong one, and it would do so silently on
    every route in the file. Two small lookups that each name their user are worth more
    than one clever one.

    404 and never 403 on a miss, api.py's house rule — a 403 would confirm the id exists
    and which workspace it belongs to.
    """
    project = (
        Project.objects.select_related('workspace', 'owner')
        .filter(Project.access_q(user))
        .distinct()
        .filter(id=project_id)
        .first()
    )
    if project is None:
        raise HttpError(404, 'Project not found')
    return project


@router.get('/extension/projects/', auth=ExtensionTokenAuth(), response=list[ExtensionProjectOut])
def list_extension_projects(request):
    """The projects this designer may attach a site to — the picker's whole contents.

    `-created_at` matches `api_projects.list_projects`, so the panel's order is the web
    app's order and the newest project a designer just made is the one at the top, next
    to the "Create project" row that sent them to make it.
    """
    projects = (
        Project.objects.filter(Project.access_q(request.auth.user))
        .select_related('workspace')
        .distinct()
        .order_by('-created_at')
    )
    return [
        ExtensionProjectOut(
            id=p.id,
            name=p.name,
            github_repo=p.github_repo,
            default_branch=p.default_branch,
        )
        for p in projects
    ]


@router.post(
    '/extension/site-origins/',
    auth=ExtensionTokenAuth(),
    response={201: SiteOriginOut, 409: ExtensionOriginTakenOut},
)
def attach_site_origin(request, payload: ExtensionSiteOriginCreate):
    """Attach the tab's origin to one of the caller's projects.

    NOT nested under `/projects/{id}/` like the session route. That path already exists
    on `SessionAuth` and a second route at the same address with different auth is the
    kind of collision that reads as a typo for years; a distinct path makes "which auth
    does this claim run under" answerable from the URL alone.

    The 400 (unclaimable), 404 (project not visible) and 409 (already claimed) all come
    from code shared with the session route. In particular the 409's `detail` is already
    written and already access-aware — it names the holder only when the caller can
    already see it — so the panel renders that sentence verbatim and authors no conflict
    copy of its own. It rides here beside `error`, which is the machine-readable half:
    the panel draws a recovery control only for `origin_claimed_mine`, and must not learn
    that by reading the sentence.
    """
    project = _project_or_404(request.auth.user, payload.project_id)
    try:
        row = origin_claim.claim(project, payload.origin, '', request.auth.user)
    except origin_claim.OriginTaken as taken:
        return 409, ExtensionOriginTakenOut(
            detail=taken.detail,
            error='origin_claimed_mine' if taken.mine else 'origin_claimed_other',
        )
    return 201, SiteOriginOut(
        id=row.id,
        origin=row.origin,
        default_branch=row.default_branch,
        verified_at=row.verified_at.isoformat() if row.verified_at else None,
        created_at=row.created_at.isoformat(),
    )
