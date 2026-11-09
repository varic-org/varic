"""Claiming one origin for one project — the act itself, with no route attached.

A LEAF: it imports `models` and `urlguard` and NOTHING from `api` or any `api_*`
sibling, which is what lets two siblings share it without either importing the other.
Two routes now perform this same act against the same uniqueness constraints — the
web app's session-auth claim (`api_extension_origins`) and the panel's bearer-token
claim (`api_extension_projects`) — and the constraints are conditional and easy to
reason about wrongly, so there is exactly one implementation of the reap, the
savepoint and the 409 copy rather than two that can drift.

TAKES A `user`, NEVER A `request`. `_conflict_detail` used to read `request.user`,
which is correct under `SessionAuth` and silently WRONG under `ExtensionTokenAuth` —
there the caller is `request.auth.user` and `request.user` is `AnonymousUser`. An
anonymous `Project.access_q` matches nothing, so the mine-check would have found no
holder and every conflict would have blamed "another Varic workspace", including the
caller's own project sitting one row away. Passing the user in makes that a call-site
decision the type system can see instead of an attribute lookup that always succeeds.
"""

import ipaddress
from urllib.parse import urlsplit

from django.db import IntegrityError, transaction
from ninja.errors import HttpError

from . import origin_match
from .models import Project, ProjectSiteOrigin
from .urlguard import UrlGuardError, validate_url

# The interim refusal of private NAMES ('http://localhost:3000' etc.) is GONE — they now
# claim per workspace (D-A3 phase 2, migration 0105: `is_private` + `scope_key` on the
# model, predicate in `urlguard.is_private_host`). Literal private ADDRESSES stay out:
# an address is not a name, and the name is the spelling that gets the scoped claim.
_LITERAL_IP_REFUSAL = (
    "'{host}' is a literal address, which can't be claimed. Claim the hostname your "
    'browser shows instead — {suggestion} works and is scoped to your workspace.'
)


def assert_claimable(origin: str) -> None:
    """Every reject here is a 400 with copy the claimant can act on."""
    # urlguard, NEVER a hand-rolled check: it is the one place that knows about
    # embedded credentials, v4-mapped v6, NAT64 and the rest, and a second syntactic
    # screen is a second thing to keep in step with it. resolve=False matches
    # ProjectSiteOrigin.save() — claiming a domain must not depend on it resolving from
    # THIS box at THIS moment.
    try:
        validate_url(origin, resolve=False)
    except UrlGuardError as exc:
        raise HttpError(400, refusal_copy(origin, exc))


def refusal_copy(origin: str, exc: UrlGuardError) -> str:
    """urlguard's message, except for a literal private IP — where "I can only read
    public sites" would send a developer hunting a typo. Since private NAMES became
    claimable, `http://127.0.0.1:8000` has a one-edit fix, so the copy hands it over.
    Gated on the SCREEN's message, not just an IP-shaped host: a URL refused for, say,
    embedded credentials must keep the message about credentials."""
    if 'private or internal network' not in str(exc):
        return str(exc)
    try:
        parts = urlsplit((origin or '').strip())
        host = parts.hostname or ''
        ipaddress.ip_address(host)
    except ValueError:
        return str(exc)
    suggestion = f'http://localhost:{parts.port}' if parts.port else 'http://localhost'
    return _LITERAL_IP_REFUSAL.format(host=host, suggestion=suggestion)


class OriginTaken(Exception):
    """The origin is already claimed. Carries BOTH halves of the answer.

    `detail` is the sentence to show. `mine` says whether the holder is a project the
    caller can already see — which is the difference between a failure they can fix
    (release it over there) and one they cannot (it belongs to a workspace they will
    never have access to), and therefore whether a recovery control is drawn at all.

    A separate exception rather than an `HttpError`, because the two callers render this
    differently: the web app's form raises a plain 409 with the sentence, and the panel
    returns a body carrying the flag as well. `mine` CANNOT be recovered by reading the
    sentence — the panel would be pattern-matching prose, and the first time that copy is
    reworded the button silently stops appearing.
    """

    def __init__(self, detail: str, mine: bool):
        super().__init__(detail)
        self.detail = detail
        self.mine = mine


def conflict(user, origin: str) -> OriginTaken:
    """The 409 copy, and whether the holder is one the caller can see.

    It says WHO holds the claim only when the caller can already see
    them — otherwise it says nothing beyond "taken".

    Naming the holding workspace unconditionally would turn this endpoint into a
    directory: probe an origin, read back a customer's workspace name. The same house
    rule the 404s follow, applied to the one status code that cannot be a 404 (the
    claimant must be able to tell "taken" from "typo", or they retype it forever).

    This matters MORE now the panel calls it. The extension shows the caller a list of
    their own projects and then, on a public origin held elsewhere, reports a holder
    that is in none of them. That juxtaposition is the honest one and it is deliberate:
    the alternative is naming a stranger's workspace inside a dropdown, which is the
    directory this docstring exists to refuse.
    """
    mine = (
        ProjectSiteOrigin.objects.select_related('project')
        .filter(Project.access_q(user, 'project__'), origin=origin)
        .filter(project__deleted_at__isnull=True)
        .distinct()
        .first()
    )
    if mine is not None:
        return OriginTaken(
            f'{origin} is already claimed by your project “{mine.project.name}”. '
            'Release it there first if you want to move it.',
            mine=True,
        )
    return OriginTaken(
        f'{origin} is already claimed by another Varic workspace. If your team owns this '
        'domain, whoever claimed it must release it — or contact support.',
        mine=False,
    )


def claim(project, raw_origin: str, default_branch: str, user) -> ProjectSiteOrigin:
    """Claim `raw_origin` for `project`.

    Raises `HttpError(400)` if the origin is unclaimable, and `OriginTaken` if it is
    already held — the caller renders that one, because the two routes render it
    differently.

    `project` is already access-checked by the caller — this function does no
    authorization of its own and must never be handed a project the caller merely
    named.
    """
    # NORMALIZE FIRST, then check. `https://App.Example.com/`, `https://app.example.com:443`
    # and `https://app.example.com.` are three spellings of ONE authorization subject; a
    # uniqueness check against the raw input would happily store all three as separate
    # claims, and each extra row is a near-miss another workspace could later claim and
    # quietly receive this project's builds through.
    origin = ProjectSiteOrigin.normalize(raw_origin)
    # THE PATTERN SCREEN COMES FIRST, and its message is the one the claimant needs: a `*` in
    # the wrong place is a typo with a fix, and putting it through urlguard instead would
    # answer "that is not a valid URL", which is true and useless. `save()` re-runs this — a
    # model must not depend on a route having been polite — but the copy is authored here.
    try:
        origin_match.assert_pattern(origin)
    except origin_match.PatternError as bad:
        raise HttpError(400, str(bad))
    assert_claimable(origin)
    # '' MEANS "FOLLOW THE PROJECT", and it is not the same as the string 'main'.
    #
    # This hardcoded 'main' when the payload said nothing — and nothing can ever change the
    # column afterwards, there is no route or UI for it. Every reader resolves the branch as
    # `origin_row.default_branch or project.default_branch` (api_extension_branches,
    # api_extension_auth), so that stored literal OUTRANKED the project's real default: a
    # project defaulting to `develop` was told by the panel header, the settings row and the
    # picker's own "default" tag that builds go to `main` — while `branch_for('')` returns ''
    # and the resolver read `develop`. The two planes disagreed, and the one the designer can
    # see was the wrong one.
    #
    # Blank falls through to the project on every read, so it also tracks a project that
    # changes its default branch later, which a copy taken at claim time never can. The
    # panel's claim never sends one at all, for the same reason: it has no branch UI, so
    # anything it stored here would be a guess outranking a fact.
    branch = (default_branch or '').strip()
    # Belt for STRAYS predating delete-releases-claims (the reported squat): the
    # unique constraints cannot see deleted_at, so a row whose holder is soft-deleted
    # still occupies the slot — and conflict_detail's live-only mine-check then
    # blames "another Varic workspace" for the caller's own dead row. Such a row is
    # garbage in any scope (its holder can never receive a build again —
    # resolve_origin excludes deleted holders); reap it instead of 409ing on it.
    # Deliberately OUTSIDE the atomic block below so the reap sticks even when the
    # insert then loses to a live holder.
    ProjectSiteOrigin.objects.filter(origin=origin, project__deleted_at__isnull=False).delete()
    try:
        # atomic(): an IntegrityError poisons the surrounding transaction, so without a
        # savepoint here the 409 below could not run a query — and under ATOMIC_REQUESTS
        # or a TestCase the whole request would still roll back.
        with transaction.atomic():
            return ProjectSiteOrigin.objects.create(
                project=project, origin=origin, default_branch=branch, created_by=user
            )
    except IntegrityError:
        raise conflict(user, origin)
