"""Bearer auth for the Chrome extension, and the origin→project resolution it enables.

Lives in its own module rather than in `api.py` for one reason: api.py is 417 lines
against a 500-line ceiling, and its docstring's constraint on the auth classes is that a
route decorator must be able to reach them AT IMPORT TIME — which a direct
`from ..auth import ExtensionTokenAuth` satisfies exactly as well as a
same-file class does. What it must never be is `api.ExtensionTokenAuth` read lazily.

This module imports nothing from `api`, so it is a leaf and can never be part of an
import cycle.
"""

from datetime import timedelta

from django.utils import timezone
from ninja.errors import HttpError
from ninja.security import HttpBearer

from .. import origin_match
from ..models import ExtensionToken, Project, ProjectSiteOrigin
from ..models.extension.extension_token import hash_token

# last_used_at is a write on a GET path, so it is coarsened: it answers "is this install
# still alive" (input to expiry policy), not "when exactly was the last call". Writing it
# per request would put a row update in front of every extension call for a field nobody
# reads at that resolution.
_LAST_USED_GRANULARITY = timedelta(minutes=5)


class ExtensionTokenAuth(HttpBearer):
    """Scoped to a USER, not a project (memo §2.1) — one designer marks up several
    products, so the token identifies the human and `site.origin` selects the project.

    `request.auth` is an ExtensionToken and DOES NOT HAVE `.project`. That is the one
    structural difference from RunnerTokenAuth and the source of every mistake available
    here: a handler that FILES WORK — a build, an asset, an answer — must resolve the
    project through `resolve_origin` below, which applies Project.access_q, and must
    never take a project id from the request body. There the origin IS the authorization
    subject, and a body-supplied project id would route around it.

    ONE ROUTE TAKES A PROJECT ID FROM THE BODY, and it is not an exception to that rule
    so much as the other side of it: `api_extension_projects.attach_site_origin`, which
    CREATES the origin→project mapping. It cannot derive a project from the origin
    because the whole request means "this origin has no project yet". The id is checked
    against `Project.access_q(request.auth.user)` before anything is written, so it
    selects among projects the caller can already reach and can never widen that set.
    The test for whether a future route may do the same: is it establishing the mapping,
    or riding it?

    `request.user` IS NOT THE CALLER on any of these routes — it is `AnonymousUser`, and
    an `access_q` built from it matches nothing while raising no error. The caller is
    `request.auth.user`. Every helper shared with the session-auth routes therefore
    takes a user argument rather than a request (see `origin_claim`).
    """

    def authenticate(self, request, token):
        if not token:
            return None
        row = (
            ExtensionToken.objects.select_related('user')
            .filter(token_hash=hash_token(token))
            .first()
        )
        if row is None or not row.is_live() or not row.user.is_active:
            # Revoked, expired, UNKNOWN and belonging-to-a-deactivated-user are all 401
            # and indistinguishable: a response that told them apart would tell a
            # stolen-token holder that the token WAS real.
            #
            # `user.is_active` is the offboarding switch. Django's own session auth refuses
            # an inactive user, so without this line the SAME human is signed out of the
            # web app and still spending money from a browser extension for up to the
            # token's 90-day life — and the person who deactivated the account has no way
            # to know that, because deactivating is exactly the action they took to stop it.
            return None
        now = timezone.now()
        if row.last_used_at is None or row.last_used_at < now - _LAST_USED_GRANULARITY:
            ExtensionToken.objects.filter(pk=row.pk).update(last_used_at=now)
        return row


# Honest about what exists: the extension has NO per-build project picker, and every
# candidate is one of the CALLER'S OWN projects (nothing leaks) — so the fix on offer is
# the claim management the web app actually has.
_AMBIGUOUS_ORIGIN = (
    '{origin} is claimed by more than one of your projects. Keep it claimed on just '
    "one — release it from the others in each project's Settings in Varic — then "
    'press Build again.'
)


def _wildcard_rows(user, normalized: str) -> list:
    """Every wildcard claim of the CALLER'S that covers `normalized`, most specific first.

    THE MATCHING IS IN PYTHON, NOT SQL, and deliberately. A `LIKE` built from a hostname the
    caller supplies is a pattern injection waiting to happen (`%` and `_` are wildcards in
    LIKE and legal in a URL), and the reverse — asking the database whether a stored pattern
    matches a value — has no portable operator at all. The candidate set is tiny: it is the
    wildcard claims of the projects THIS caller can reach, which is a handful, and it is
    reached only when the indexed exact lookup already missed.

    `access_q` and the soft-delete guard are applied here for the same reasons the exact
    lookup applies them — this is a second door to the same authorization decision, and a
    door that forgot one of them would be the whole bug.
    """
    candidates = (
        ProjectSiteOrigin.objects.select_related('project')
        .filter(Project.access_q(user, 'project__'))
        .filter(project__deleted_at__isnull=True)
        .filter(origin__contains=f'//{origin_match.WILDCARD}.')
        .distinct()
    )
    hits = [row for row in candidates if origin_match.matches(row.origin, normalized)]
    # MOST SPECIFIC FIRST, so a tie between `*.example.com` and `*.eu.example.com` for
    # `a.eu.example.com` is decided rather than left to row order. Only a genuine tie — two
    # equally specific patterns on two of the caller's projects — reaches the ambiguity
    # branch below, which is the same answer the exact path gives for the same situation.
    hits.sort(key=lambda row: origin_match.specificity(row.origin), reverse=True)
    if len(hits) > 1 and origin_match.specificity(hits[0].origin) != origin_match.specificity(
        hits[1].origin
    ):
        return hits[:1]
    return hits[:2]


def resolve_origin(
    user, origin: str, project_hint=None
) -> tuple[Project, ProjectSiteOrigin] | None:
    """The authorization step. Returns None when the caller may not reach the origin —
    the CALLER turns that into a 404, never a 403 (api.py's house rule: tenant
    boundaries stay opaque, so a caller cannot distinguish forbidden from nonexistent).

    Three things here are load-bearing and each is a bug if dropped:

      * `.distinct()` — access_q joins through workspace memberships, which is
        multi-valued. A user who is an ACTIVE member twice (invited, left, re-invited)
        gets the project row back twice and `.get()` raises MultipleObjectsReturned,
        turning a legitimate request into a 500. The access_q docstring says so
        outright: "Callers must .distinct()".
      * an EXPLICIT `deleted_at__isnull=True` — access_q carries a soft-delete clause,
        but this path reaches the project from a bearer token via a joined row, and
        project.py's comment is precise that bypass paths "carry their own explicit
        guard". Belt and braces here is not redundancy: the guard is what stops a build
        being accepted against a project inside its purge window.
      * the origin is NORMALIZED before lookup, or `https://App.Acme.com/` misses a row
        that plainly exists.

    MORE THAN ONE MATCH is possible only for private origins (D-A3 phase 2: public ones
    are globally unique, private ones per scope — and access_q has already filtered to
    the caller's own rows, so every candidate is a project the caller may reach).
    `project_hint` breaks the tie. That is SELECTION, not authorization: the hint can
    only pick among rows access_q already vetted, so it stays as untrusted as ever
    (untrusted-hint test: test_extension_ingest). No usable hint → HttpError 400 with
    copy the designer can act on, raised HERE so every route hands back the same
    sentence — deliberately NOT the opaque 404, because nothing is being hidden from
    the caller: every candidate is their own project.
    """
    normalized = ProjectSiteOrigin.normalize(origin)
    if not normalized:
        return None
    matches = (
        ProjectSiteOrigin.objects.select_related('project')
        .filter(Project.access_q(user, 'project__'), origin=normalized)
        .filter(project__deleted_at__isnull=True)
        .distinct()
    )
    rows = list(matches[:2])
    if not rows:
        # NO EXACT CLAIM — try the WILDCARDS, and only then. A preview host is a family
        # (`uf-1234.example.com`, `uf-1236.example.com`, one per branch) that nobody can enumerate at
        # setup time, so `https://*.example.com` is claimable; see `origin_match` for the shape
        # and for why every claim is workspace-scoped.
        #
        # EXACT FIRST IS NOT AN OPTIMISATION, IT IS THE PRECEDENCE RULE. A claim on one host
        # is a more deliberate statement than a claim on a family, so it must win — and
        # running the cheap indexed lookup first is what makes that ordering structural
        # rather than something a sort has to remember.
        rows = _wildcard_rows(user, normalized)
    if not rows:
        return None
    if len(rows) == 1:
        return rows[0].project, rows[0]
    if project_hint is not None:
        # Targeted re-query rather than scanning the two fetched: a caller in THREE
        # scopes all claiming this origin may hint at the row the [:2] slice missed.
        # D-A2's hand-validation obligation: the hint comes out of the open packet, so
        # it can be any JSON value — coerce before it reaches a query.
        try:
            hinted_id = int(str(project_hint))
        except (TypeError, ValueError):
            hinted_id = None
        if hinted_id is not None:
            row = matches.filter(project_id=hinted_id).first()
            if row is not None:
                return row.project, row
    raise HttpError(400, _AMBIGUOUS_ORIGIN.format(origin=normalized))
