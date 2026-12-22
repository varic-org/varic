""" "Connect GitHub": the account-level identity round trip (plan §6, slice 1).

The near-twin of `api_workflow_slack_oauth.py`, with one deliberate difference that is
the whole point of the slice: **the signed state carries a USER, not a project.** A
`Connection` cannot exist before its project (non-nullable FK), so the create-project
wizard's "Connect GitHub" has to establish an identity while no project exists yet.
`project_id` rides along only to steer the browser back to where it started.

`router` IS api_workflow.py's router, read once at module scope through the late-bound
view — importing this module is what REGISTERS these routes, and api_workflow.py's
import order is the registration order.

The callback leg lives next door in `api_workflow_github_oauth_callback.py`, and the split
is along auth: this route is session-authed and answers JSON, that one is `auth=None`, trusts
the signed state minted here, and only ever redirects. `_SALT` stays here because this is
where the state is MINTED and where its shape is declared; the callback imports it.

**THE ROUND TRIP IS NEVER SHORT-CIRCUITED** (D2). `start` does not look at what the
caller already holds, and must not learn to: GitHub's own account picker is the ONLY
place a person can choose *which* account they mean, so reusing an existing grant
because one exists would make a second GitHub account permanently unreachable. Every
press is a full browser trip.
"""

from ninja.errors import HttpError

from .api_workflow_ns import aw

router = aw.router

_SALT = 'github-oauth'


@router.get('/github/oauth/start/')
def github_oauth_start(
    request, project_id: int = None, desktop: bool = False, handoff: bool = False
):
    """Begin the GitHub App install. Session-authed; the CALLER is signed into `state`,
    because the identity being connected is theirs and the callback binds to it.

    `project_id` is optional and is NOT authorized here on purpose: it never selects a
    row, grants nothing, and is echoed back only so the browser lands where it left —
    the wizard runs before any project exists, which is why it is optional at all.

    `desktop` says WHERE THE BROWSER MUST BE RETURNED TO, and it is SIGNED rather than
    re-read at the callback: the callback is `auth=None` and reached by a redirect from
    github.com, so a flag on its own query is whatever the last hop wrote. The caller that
    sets it is the hosted page inside the desktop app's cloud view
    (`apps/frontend/src/hooks/useGitHubRoundTrip.ts`), whose consent screen opens in the
    SYSTEM browser; a page in an ordinary browser never passes it. It is SELF-DECLARED, and
    that is all it needs to be: it only chooses where the caller's OWN browser is returned
    to — `/open` and, signed out, the sign-in detour — and never who may complete the flow,
    which stays bound to the `user_id` signed beside it.

    `handoff` says the desktop app that started this can FINISH it: the callback then hands the
    browser's answer to the app, which is signed in already, instead of asking that browser to
    sign in (`api_workflow_github_oauth_finish.py`). An app that does not say so keeps the
    sign-in. Signed and self-declared like `desktop`, and as harmless: it picks the road, never
    who may complete.

    `connect_id` IS THE ANSWER TO "WHICH GRANT DID *I* JUST MAKE". It is minted here,
    signed into the state, and stamped on the row by the callback, so the surface that
    started the trip can name the grant it produced. The create wizard has no project to
    name one by and a user may now hold several — without this the wizard would be back to
    "whatever account this user has", which is the resolution D2 was answered against.
    """
    from uuid import uuid4

    from django.conf import settings
    from django.core import signing

    from .github_app import authorize_url, install_url

    if not (settings.GITHUB_CLIENT_ID and settings.GITHUB_CLIENT_SECRET):
        raise HttpError(503, 'GitHub OAuth is not configured')
    if not (settings.GITHUB_OAUTH_REDIRECT_URI and settings.GITHUB_OAUTH_SUCCESS_URL):
        raise HttpError(
            503,
            'GitHub OAuth is not configured: set GITHUB_OAUTH_REDIRECT_URI and GITHUB_OAUTH_SUCCESS_URL',
        )
    # THE SLUG IS GUARDED LIKE THE REST, and the argument is about `install_url`, NOT about the
    # button. Connect opens `authorize_url`, which needs only `client_id` and works fine on a box
    # with no slug at all — so "this button would 404" is no longer the reason and must not be
    # written as if it were.
    #
    # The reason is that a grant without repositories is not a connection. `settings.py` defaults
    # `GITHUB_APP_SLUG` to '', which builds `https://github.com/apps//installations/select_target`
    # — a URL that looks right in a log line, opens, and 404s on github.com. That URL is handed
    # over in this very response as `install_url`, it is where the callback chains every first
    # connect, and it is the only door out of `incomplete`. Let the press through and the box
    # produces identities that can never reach a repository, each failing later, somewhere else,
    # reading as "GitHub is broken" rather than as "this box is unconfigured". The repository
    # grant is the point of connecting, so refusing at the start is refusing at the honest end.
    #
    # It has been wrong in production before for a subtler reason than being empty: the slug was
    # checked against the org name BY LENGTH, and `varic-uat` and `varic-org` are both nine
    # characters. `.env.example` marks it REQUIRED for the same reason — a fresh clone that
    # leaves it blank is the 503 this raises, and the operator deserves the clue up front.
    if not settings.GITHUB_APP_SLUG:
        raise HttpError(503, 'GitHub OAuth is not configured: set GITHUB_APP_SLUG')
    connect_id = uuid4().hex
    state = signing.dumps(
        {
            'user_id': request.user.id,
            'project_id': project_id,
            'desktop': bool(desktop),
            'handoff': bool(desktop and handoff),
            'connect_id': connect_id,
            # FALSE HERE, ALWAYS. `chained` is written True by the callback and by nothing else —
            # see the chain at the bottom of `api_workflow_github_oauth_callback.py`. A state
            # minted before that code shipped carries no `chained` key at all, which
            # `data.get('chained')` reads as falsy, so an in-flight round trip from the previous
            # deploy behaves exactly like a new one.
            'chained': False,
        },
        salt=_SALT,
    )
    # NOTHING IS CHECKED FIRST. No "you already have a grant" branch here or anywhere below
    # — see the module docstring: a silent reuse is a second GitHub account nobody can reach.
    #
    # `url` IS AUTHORIZE, AND CONNECT IS THE IDENTITY DOOR. This is the THIRD turn of this
    # decision and the first one that asks what Connect is FOR rather than which github.com page
    # can do the most. Written out so the fourth reader does not re-derive it from the endpoints:
    #
    #   Turn 1 — `installations/new`. It installs the App, and with the App already installed
    #   anywhere GitHub has nothing to install, so it renders that installation with a
    #   `Configure` link. No consent screen, no `code`, no callback, no error. *"we reach dead
    #   end.. on click of it nothing happen"*.
    #
    #   Turn 2 — `installations/select_target`. Chosen because it ALWAYS renders the "where
    #   should this be installed" chooser, which made "connect a different organisation"
    #   reachable — the one thing authorize genuinely cannot do. It shipped. It failed the same
    #   way, one step later: with the App already installed ON THE ACCOUNT BEING PICKED, GitHub
    #   renders the installation's SETTINGS page and never redirects back. The frontend poll
    #   spends its full three minutes and lands in `abandoned`. The maintainer hit this in the
    #   shipped app, twice.
    #
    # Turn 2's reasoning was true about GitHub and wrong about the JOB. Adding an organisation
    # is not what Connect is for. Connect is the IDENTITY door: its whole contract is "press this
    # and be connected", and `login/oauth/authorize` is the only endpoint that keeps that
    # contract — it authorizes a USER whether or not an installation exists and ALWAYS redirects
    # back with a `code`. An already-authorized user seeing no screen at all is not the failure
    # turn 2 called it; it is a one-press connect.
    #
    # THE REPOSITORY GRANT IS A SEPARATE JOB WITH ITS OWN LABELLED DOORS, and this product
    # already ships two of them — the kebab's "Add another organization…"
    # (`GitHubSlot.tsx`) and `incomplete`'s "Choose repositories" (`githubStatus.ts`). Both open
    # `install_url`. A door a user can read the name of beats a door hidden inside a button
    # labelled something else, which is what turn 2 built.
    #
    # AND THE CALLBACK CHAINS, so nobody has to find those doors on a first connect: when the
    # token that just landed reaches NO installation, the callback re-signs the state and sends
    # the browser straight on to `install_url` (bottom of `api_workflow_github_oauth_callback.py`).
    # Identity first, grant second, one press. That is why `url` may be the door that
    # cannot grant repositories.
    #
    # THIS DOES NOT REOPEN D2. The objection D2 rests on is that GitHub's own picker is the only
    # place a person chooses WHICH ACCOUNT — and `select_target` is no better at that than
    # authorize is: it lists the install targets of whoever is signed in to github.com in that
    # browser, exactly the constraint authorize has. The GitHub connect design
    # already concedes there is no `prompt=select_account` and that no picker was faked. D2 is
    # about the DATA MODEL (several grants per user, never a silent reuse) and that is untouched
    # below: nothing is checked first, every press is a full browser trip.
    #
    # `url` AND `authorize_url` ARE NOW THE SAME STRING, deliberately. Two names that MEAN the
    # same thing is a smaller problem than the collision this replaces — `url` == `install_url`,
    # two names for two different jobs, which hid the authorize door so completely that no
    # frontend file read it for twelve days. `url` stays because the cloud backend, the web
    # bundle and the desktop OTA bundle are three separate deploys: every already-installed
    # desktop app reads `urls['url']` until it takes a new bundle.
    #
    # All three share ONE signed `state` and ONE `connect_id`, so whichever door a surface opens,
    # the redirect comes back to the same callback naming the same grant. Minting the second URL
    # from a second round trip would give that surface two connect ids for one identity.
    return {
        'url': authorize_url(state),
        'install_url': install_url(state),
        'authorize_url': authorize_url(state),
        'connect_id': connect_id,
    }
