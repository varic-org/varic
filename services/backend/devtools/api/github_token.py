"""The ONE route that copies a GitHub grant's token off this box, and who may ask.

**Why it exists.** "Connect GitHub" produces a CLOUD record — `devtools.GitHubAccount`, its
token Fernet-encrypted at rest — and a LOCAL desktop project's runner resolves credentials
from the orchestrator's own sqlite on the user's machine. So for a local project the grant has
to cross once, or the button can only ever refuse. `docs/private/CONNECT_GITHUB_PLAN.md` risk **R-4**
names the shape this must take: *"prefer the cloud brokering a single-use handoff that the
desktop redeems and seals"* — the cloud brokers, the desktop seals, and nothing plaintext
lands in the local `connections` table (`orchestrator/db/schema.py:326`, "NOT encrypted yet").

**It is modelled on `runner_host.runner_credentials`, deliberately**, because that is this
repo's existing answer to the same question — the one endpoint that hands a decrypted secret
to a caller outside the box. Three properties are copied wholesale:

  * **The caller names nothing it does not own.** `runner_credentials` derives the project
    SOLELY from the runner token, so one runner can never read another project's secrets.
    Here the grant is derived SOLELY from a `connect_id` filtered to `request.user` — never
    "the caller's GitHub account", which with several grants per person (D2) would be a coin
    toss, and never a `project_id`, which would let this route answer about a grant the
    caller merely reached rather than one they just made.
  * **`Cache-Control: no-store`**, so no proxy or browser keeps a copy.
  * **Never logged.** Nothing here writes the token, its prefix, or its length anywhere.

**Its own module, and not a fourth route in `api_workflow_github_repos.py`.** That file is
"what did you grant, which repo does this project use, and the delete" — three reads and a
write over a grant. This copies a live push credential to a client. Whoever asks *"what can
read a user's GitHub token out of our database?"* should find one file with one route in it,
not a paragraph inside a module about repository listings.

**On the devtools surface rather than the workflow one, and that is not incidental.**
`check_api_parity.py`'s check B holds the two backends' WORKFLOW route sets equal, so a
`/api/agent/workflow/github/token/` would owe a local twin — and the only honest local twin
of "hand me the token" is a proxy, which would put a raw credential behind a route the
renderer can reach same-origin. The devtools surface is not symmetry-checked, so the
orchestrator's half can be what it needs to be: a route gated on the per-spawn host token
that only the Electron main process holds (`web_credentials.github_token_export`).

**The residual, stated rather than hidden.** A signed-in WEB session can call this too, since
session auth is what it has. It is narrowed as far as it can be without a new record — the
caller must present a `connect_id` its own round trip minted, so there is nothing here to
enumerate — but the raw token does become reachable to first-party browser code that already
holds the session, which is a genuine step down from "the token never leaves the server".
That is the price of a local project having a working GitHub at all, and it is recorded in
`docs/private/CONNECT_GITHUB_PLAN.md` §0 beside R-4 rather than left for someone to discover.
"""

from django.http import HttpResponse
from ninja.errors import HttpError

from ..api import router
from ..models import GitHubAccount
from ..schemas import GitHubGrantTokenOut


@router.get('/github/token/', response=GitHubGrantTokenOut)
def github_grant_token(request, response: HttpResponse, connect_id: str = ''):
    """The token of the grant `connect_id` names, for the desktop shell to seal.

    `connect_id` IS REQUIRED, and a blank one is a 404 rather than "the user's account". The
    id is minted by `github/oauth/start/`, signed into the OAuth state, and stamped on the row
    by the callback — so presenting one is evidence that this caller ran the round trip that
    made this grant. Filtered to `request.user` on top, because the id travels through a
    browser and a guessed one must never name somebody else's identity.

    404, NOT 403, on every refusal: the same rule `link-repo` applies to a repository outside
    the grant. A distinguishable refusal tells a prober that an id is real.

    A PENDING GRANT ANSWERS TOO, and that is correct rather than sloppy: an org install
    awaiting approval still carries the user token GitHub minted alongside it, the desktop
    seals exactly what the cloud would spend, and `_granted` is the one place that decides
    what a grant can DO. A grant with no token at all is a 404 — there is nothing to hand
    over, and a 200 with an empty string would have the shell seal a blank and report success.
    """
    account = (
        GitHubAccount.objects.filter(user=request.user, connect_id=connect_id).first()
        if connect_id
        else None
    )
    if account is None or not account.token:
        raise HttpError(404, 'No GitHub connection matches that id.')
    response['Cache-Control'] = 'no-store'
    return GitHubGrantTokenOut(token=account.token, account_login=account.account_login)
