"""What the extension's branch picker may offer (memo §2.1).

The panel has always said "Opens a PR against <branch>" with a `change` button beside it
that answered "choosing a branch is not built yet". The BACKEND has been ready the whole
time — `extension_resolve.branch_for` ranks `site.branch` second, but only when
`site.branch_source` says a HUMAN chose it, precisely so a placeholder can never be read as
an answer. This route is the missing half: the list the human chooses from.

Its own file rather than a fifth route in `api_extension_auth.py` (which owns minting,
listing, revoking, whoami and the site probe) because this one has a property none of those
have: it makes an OUTBOUND call, with the project's credential, on a request an untrusted
origin string reached. The failure modes are about GitHub, not about tokens.
"""

from ninja.errors import HttpError

from .. import api, repo_branches
from ..branch_naming_shape import BRANCH_MAX_LEN
from ..extension.auth import ExtensionTokenAuth, resolve_origin
from ..schemas import ExtensionBranchesOut

router = api.router


@router.get('/extension/branches/', auth=ExtensionTokenAuth(), response=ExtensionBranchesOut)
def extension_branches(request, origin: str = '', q: str = ''):
    """The repo's branches, for the picker the panel opens against the current tab.

    `q` is what a designer is typing. Empty (the default) means the old question — the
    repo's branches, capped. Non-empty means GitHub's GraphQL `refs(query:)`, a
    case-insensitive SUBSTRING search over the whole repo: the cap made the picker unusable
    on a 2000-branch repo, where the branch someone just cut is very unlikely to be in the
    first 300 and a client-side filter over those 300 can never reach it.

    `total` comes back with it and is EXACT, which is the point. The bug this route was
    written to fix was a picker telling a designer "this repo has 300" about a repo with
    thousands, because a capped page was the only thing it could count.

    Resolution goes through `resolve_origin` and nowhere else — the same tenant boundary,
    the same opaque 404 and the same sentence as `/extension/site/`. A project id is NEVER
    taken from the request: the token identifies a human, and the origin selects which of
    that human's projects may answer.

    LIVE, NOT CACHED. `repo_branches` keeps a 5-minute cache for the create-stream picker,
    and this route bypasses the READ (`refresh=True`) because the two are asked differently:
    `/extension/site/` fires on every tab switch and must be cheap, while this fires when a
    designer deliberately opens a picker — usually right after cutting the branch they are
    looking for. A picker that cannot see a branch made a minute ago is the reason people
    stop trusting pickers. On the UNFILTERED path the fetch still WRITES the cache, so the
    streams picker gets the benefit.

    A SEARCH (`q`) does not touch that cache at all — not the read, not the write. It is
    keyed on the project alone, so a search result stored there would be handed to the
    create-stream picker as though it were the repo's whole branch list, and an unfiltered
    hit would come back as a search result. `repo_branches._search` carries the long version.

    NOT LOGGED, for the same reason as `/extension/site/`: an info line carrying `origin`
    accumulates a browsing history of the designer's day in a file with a far wider
    audience than the tabs it describes.
    """
    resolved = resolve_origin(request.auth.user, origin)
    if resolved is None:
        # 404 for BOTH "nobody has claimed this" and "claimed by a project you cannot
        # reach", NEVER 403 (api.py's house rule, R181). Byte-identical to the refusal from
        # `/extension/site/` and `/extension/builds/` — a panel that gets three different
        # sentences for one condition sends the designer looking for the difference.
        raise HttpError(404, 'No project is connected to this site.')
    project, origin_row = resolved
    if len(q) > BRANCH_MAX_LEN:
        # THE ONLY GUARD LEFT ON `q`, and the only one worth keeping: nothing longer than a
        # branch name can be inside one, so this is a fact rather than a guess about which
        # bytes a designer's repository is allowed to use. Its predecessor refused a
        # character list because `q` was interpolated into a URL path segment; it is a
        # GraphQL variable now, so there is nothing to escape and nothing to refuse.
        #
        # AFTER the boundary check on purpose: an origin nobody has claimed must answer
        # byte-for-byte the same way whatever else was in the query string (R181).
        raise HttpError(400, f'A branch name stays under {BRANCH_MAX_LEN} characters.')
    result = repo_branches.fetch(project, refresh=True, query=q)
    if result.reason == repo_branches.NOT_CONNECTED:
        # 409, matching this API's use of it for "your state is wrong, here is what to fix"
        # — and deliberately NOT a 200 with an empty list, which would read as "this repo
        # has no branches" and send the designer looking for a repo problem that is really
        # a missing credential in Varic. The distinction between "we could not ask" and
        # "there is nothing to show" is already load-bearing in this feature.
        raise HttpError(409, 'Connect this project to GitHub in Varic to choose a branch.')
    if result.reason == repo_branches.UNREACHABLE:
        # 502, the house code for an upstream that would not answer (api_streams.py's
        # compare route reasons the same way). Distinct from the 409 on purpose: the
        # remedies are "connect GitHub" and "try again", and the panel should not have to
        # parse a sentence to tell them apart. A GraphQL 200 carrying an `errors` array, or
        # a null `repository`, arrives here too — see `repo_branches._refs`.
        raise HttpError(502, 'GitHub did not answer, so its branches could not be listed.')
    # Identical precedence to `/extension/site/`: the ORIGIN'S branch wins, because one
    # project commonly serves staging and prod from two origins and the target belongs to
    # the deployment, not the repo.
    default = origin_row.default_branch or project.default_branch
    if q:
        # NOTHING IS PREPENDED HERE. `develop` is not an answer to "branches containing
        # feat", and every row in this list is a control that stamps
        # `branch_source: 'user_selected'` — so a row that does not match what was asked is
        # a one-click way to open the pull request against the wrong branch. A default that
        # DOES match arrives from GitHub on its own.
        return ExtensionBranchesOut(
            branches=result.names,
            default_branch=default,
            truncated=not result.complete,
            query=q,
            match='substring',
            total=result.total,
        )
    # The current target leads the list even when GitHub never listed it (a branch not yet
    # pushed, or a project default that is stale) — otherwise the picker has no row for the
    # branch the panel is showing, and "leave it as it is" becomes unavailable.
    head = [default] if default else []
    return ExtensionBranchesOut(
        branches=head + [b for b in result.names if b != default],
        default_branch=default,
        truncated=not result.complete,
    )
