"""GitHub App primitives: the install URL, the code→user-token exchange, "who is this
token?", and "what did this installation grant?".

The twin of `slack.py`'s OAuth half, and deliberately just as small. A LEAF: it reads
settings and calls github.com, and knows nothing about our models or routes.

Scope note — this is the App's **user-token** half, which is plain OAuth: no JWT, no PEM.
The App acting as itself is `github_app_token.py`.

`requests` because `integrations/github.py` already uses it — one HTTP client for the
one vendor.
"""

import requests

from .integrations.github import API_VERSION, GITHUB_API, JSON_ACCEPT

_OAUTH_TOKEN_URL = 'https://github.com/login/oauth/access_token'
_TIMEOUT = 15

#: The repositories endpoint pages at 100. Ten pages is a BOUND, not a promise: 1,000
#: repositories is already past the point a picker is usable, and `while True` over a
#: vendor's pagination is how one API change turns a listing into an endless loop. Same
#: reasoning, and the same shape, as `integrations/github.py`'s FILES_MAX_PAGES.
REPOS_PER_PAGE = 100
REPOS_MAX_PAGES = 10

#: How many of a grant's installations `granted_repositories` will walk.
#:
#: A BOUND, and the same kind REPOS_MAX_PAGES is: each installation costs up to
#: REPOS_MAX_PAGES requests, so an unbounded fan-out turns one page load into hundreds of
#: calls against a third party's rate limit. Eight is personal-plus-seven-organisations,
#: which is past any shape we have seen and well short of the point where the walk itself
#: becomes the problem. Past it a flat picker is unusable anyway.
INSTALLATIONS_MAX = 8


class GitHubOAuthError(Exception):
    """GitHub refused the exchange, or answered with something unusable."""


class GitHubTokenRevoked(GitHubOAuthError):
    """GitHub answered 401 — the grant is gone on THEIR side.

    Its own class because it is the one failure with a durable meaning: the user revoked
    the authorization or uninstalled the App on github.com, so retrying cannot help and
    the stored row is now a lie. Every other refusal (rate limit, 5xx, a network blip) is
    transient and must not touch the account's status.
    """


def _auth_headers(token: str) -> dict:
    """The three headers every user-to-server call needs, in one place.

    `X-GitHub-Api-Version` pins the REST contract; letting two call sites carry their own
    copy is how one of them silently ends up on a different version of it.
    """
    return {
        'Authorization': f'Bearer {token}',
        'Accept': JSON_ACCEPT,
        'X-GitHub-Api-Version': API_VERSION,
    }


def authorize_url(state: str) -> str:
    """THE CONNECT ENTRY POINT. Plain OAuth authorize — always returns a `code`.

    INSTALL AND AUTHORIZE ARE DIFFERENT ENDPOINTS, and conflating them is what dead-ended
    the connect flow. `install_url` below sends the browser to *install the App*;
    with the App **already installed** GitHub has nothing to install, so it renders the
    existing installation with a `Configure` link instead of a consent screen — no `code`,
    no callback, no connection, and no error either. The flow simply stops.

    This endpoint has no such state: it authorizes a USER, whether or not an installation
    exists, and always redirects to `GITHUB_OAUTH_REDIRECT_URI` with a `code`. Which is why
    "Connect GitHub" is this, and finishing an install is the other one.

    (The install path appeared to work at first because the App has *"Request user
    authorization during installation"* on — so the FIRST install also authorized. That is
    a property of the one-time install, not of the button.)

    Signed `state` rides through the round trip and comes back verbatim on the callback.
    """
    from urllib.parse import urlencode

    from django.conf import settings

    q = urlencode(
        {
            'client_id': settings.GITHUB_CLIENT_ID,
            'redirect_uri': settings.GITHUB_OAUTH_REDIRECT_URI,
            'state': state,
        }
    )
    return f'https://github.com/login/oauth/authorize?{q}'


def install_url(state: str) -> str:
    """The App's INSTALL URL — where repository access is granted, and nothing else.

    NOT THE CONNECT ENTRY POINT (see `authorize_url`). This is the way OUT of `incomplete`,
    and the ONLY page on github.com where a user chooses WHICH account or organisation
    Varic may see. It carries the same signed `state`, so the install's own redirect lands
    on our callback like any other.

    THE CALLBACK IS NOW A CALLER OF THIS, and it is the most common one. `github_oauth_callback`
    chains here on its own when the token it just minted reaches no installation: identity is
    settled by `authorize_url`, then the browser is sent straight on to this page to grant
    repositories, so one press of Connect does both. That does not make this the entry point —
    it is still reached only with a grant already in hand, which is exactly what stops it being
    asked to answer the question `authorize_url` answers. The rest of its callers are the two
    labelled controls that say what this page is for: `incomplete`'s "Choose repositories" and
    the Integrations kebab's "Add another organization…".

    The chain re-signs the state and marks it, because this page CAN legitimately end without an
    installation (the user closes it, or picks nothing), and a callback that chained on every
    empty probe would bounce between here and itself forever.

    `select_target`, NOT `installations/new`. The two differ in exactly the case that was
    hit: with the App already installed on a personal account, `installations/new`
    rendered that one installation with a `Configure` link and no way
    to reach a DIFFERENT organisation — the picker never appeared. `select_target` reaches an
    account that does NOT have the App, which `installations/new` could not, and that is the
    whole of why it is the one named here.

    IT DOES NOT ALWAYS RENDER THE CHOOSER, and this docstring said it did. The claim was
    *"whether or not one already has it. Verified against a shipped App (cursor)"* — and the
    verification did not hold: it was an observation of one App in one browser state, written
    down as a property of the endpoint. Pick an account that ALREADY has the App and github.com
    renders that installation's SETTINGS page instead, with no redirect back and no error. The
    maintainer hit it twice in the shipped app, and it is what forced Connect off this page and
    on to `authorize_url`. The wrong sentence is recorded rather than deleted because it is the
    reason a whole turn of this design was spent: a "verified" that only ever exercised the
    easy half reads exactly like a verified that did not.

    So this page is still the right door for its JOB — granting repositories, where the user
    has come to pick a target — and still the wrong one for "press this and be connected".
    """
    from urllib.parse import urlencode

    from django.conf import settings

    q = urlencode({'state': state})
    slug = settings.GITHUB_APP_SLUG
    return f'https://github.com/apps/{slug}/installations/select_target?{q}'


def install_on_url(state: str, owner_id: int, repo_id: int) -> str:
    """The install page for ONE account, with one repository already picked."""
    from urllib.parse import urlencode

    from django.conf import settings

    q = urlencode({'suggested_target_id': owner_id, 'repository_ids[]': repo_id, 'state': state})
    return f'https://github.com/apps/{settings.GITHUB_APP_SLUG}/installations/new/permissions?{q}'


def oauth_exchange(code: str) -> dict:
    """Exchange the OAuth `code` for a USER access token. Returns the parsed body
    (access_token, scope, token_type, …). Raises GitHubOAuthError on refusal.

    `Accept: application/json` is load-bearing: without it GitHub answers this one
    endpoint in `application/x-www-form-urlencoded`, and `.json()` raises on a body
    that is not actually an error.

    GitHub reports failure with **HTTP 200** and an `error` key, so the status code is
    not the check — the body is.
    """
    from django.conf import settings

    resp = requests.post(
        _OAUTH_TOKEN_URL,
        data={
            'client_id': settings.GITHUB_CLIENT_ID,
            'client_secret': settings.GITHUB_CLIENT_SECRET,
            'code': code,
            'redirect_uri': settings.GITHUB_OAUTH_REDIRECT_URI,
        },
        headers={'Accept': 'application/json'},
        timeout=_TIMEOUT,
    )
    data = resp.json()
    if data.get('error'):
        raise GitHubOAuthError(data['error'])
    if not data.get('access_token'):
        raise GitHubOAuthError('no_access_token')
    return data


def authenticated_user(token: str) -> dict:
    """`GET /user` — who the token acts as. Returns the parsed body (`login`, `type`, …).

    The login is what the Integrations row and the wizard show, so the user can see
    WHICH GitHub account they connected; a token acts as a person and the product must
    say which person.
    """
    resp = requests.get(f'{GITHUB_API}/user', headers=_auth_headers(token), timeout=_TIMEOUT)
    if resp.status_code != 200:
        raise GitHubOAuthError(f'user_lookup_{resp.status_code}')
    return resp.json()


def user_installation_ids(token: str) -> list[int]:
    """`GET /user/installations` — the ids of THIS App's installations this token can reach.

    THE PENDING STATE'S ONLY ESCAPE HATCH. When a non-admin requests an org install GitHub
    creates no installation and sends no webhook we listen for, so nothing in this product
    would ever notice an admin approving it — `Check again` re-read a stored string and could
    not possibly succeed. This is the one question that can be asked instead, because the
    installation whose id we need is precisely what did not exist when the row was written.

    Scoped to the App by construction: a user-to-server token only ever sees installations of
    the App that minted it, so an id from here is one of ours and needs no filtering.

    ONE PAGE, and 100 of them. This is "which installations exist for me", and a person has
    their own account plus the organisations they installed the App on — `INSTALLATIONS_MAX`
    is a smaller bound than the page anyway, so paging would be answering a question nobody
    can reach. Raises like its neighbour: `GitHubTokenRevoked` on 401, `GitHubOAuthError`
    otherwise, because only the first has a durable meaning.
    """
    resp = requests.get(
        f'{GITHUB_API}/user/installations',
        headers=_auth_headers(token),
        params={'per_page': REPOS_PER_PAGE},
        timeout=_TIMEOUT,
    )
    if resp.status_code == 401:
        raise GitHubTokenRevoked('installations_401')
    if resp.status_code != 200:
        raise GitHubOAuthError(f'installations_{resp.status_code}')
    installations = resp.json().get('installations') or []
    return [i['id'] for i in installations if isinstance(i.get('id'), int)]


def installation_repositories(token: str, installation_id: int) -> list[dict]:
    """The repositories this installation grants, as `{full_name, private, push}`.

    The USER-TO-SERVER listing (`GET /user/installations/{id}/repositories`), not the
    installation's own — it answers for what THIS token can reach inside the installation.
    That is what a picker must show: an org installation can grant a repository the
    signed-in user has no access to, and offering it would be a choice that fails at clone
    time, which is the exact class of error the picker exists to make unreachable.

    TRIMMED HERE, not at the call site. A GitHub repository object carries ~90 fields; let
    one past this seam and the route module, the wire schema and the tests all learn the
    vendor's shape. This module exists so that exactly one place does.

    Raises `GitHubTokenRevoked` on 401 and `GitHubOAuthError` on anything else GitHub
    refuses — the caller has to be able to tell "the grant is gone" from "GitHub is having
    a bad minute", because only the first one should rewrite our stored status.
    """
    repos = []
    for page in range(1, REPOS_MAX_PAGES + 1):
        resp = requests.get(
            f'{GITHUB_API}/user/installations/{installation_id}/repositories',
            headers=_auth_headers(token),
            params={'per_page': REPOS_PER_PAGE, 'page': page},
            timeout=_TIMEOUT,
        )
        if resp.status_code == 401:
            raise GitHubTokenRevoked('repos_401')
        if resp.status_code != 200:
            raise GitHubOAuthError(f'repos_{resp.status_code}')
        batch = resp.json().get('repositories') or []
        repos.extend(
            {
                'full_name': r.get('full_name') or '',
                'private': bool(r.get('private')),
                'push': bool((r.get('permissions') or {}).get('push')),
            }
            for r in batch
        )
        # A short page is the last page. GitHub also serves `Link: rel="next"`, but a count
        # comparison needs no header parsing and is wrong only when a full page happens to
        # be the last — costing one wasted request, never a wrong answer.
        if len(batch) < REPOS_PER_PAGE:
            break
    return repos


def granted_repositories(token: str) -> tuple[list[int], list[dict]]:
    """`(installation ids, repositories)` — everything this grant reaches, across ALL of them.

    ONE INSTALLATION WAS NEVER THE SHAPE. A GitHub App is installed per ACCOUNT: the user's
    own, plus one for every organisation they add it to. We stored a single `installation_id`
    and listed from that one, so a second organisation's repositories were invisible — *"what
    if i want to connect to another org.. and one org is already connected"* has no answer
    while the listing has one key. This asks `GET /user/installations` and walks every
    installation it names, up to `INSTALLATIONS_MAX`.

    THE IDS COME BACK TOO, because the caller has to record whether this grant has ANY
    installation: that is the whole of the `connected` / `incomplete` distinction, and it is
    now answered by the probe every read makes rather than by a stored id only the OAuth
    callback ever wrote.

    NO ORGANISATION AXIS IS ADDED, deliberately. A repository is `owner/name`, so the org is
    already on every row of the flat list; a selector would make the user pick a scope before
    they can search for a repository whose name they already know, and would need its own
    empty, loading and "you have one org" states to say nothing the list does not.

    Raises exactly what its two halves raise — `GitHubTokenRevoked` on 401, `GitHubOAuthError`
    otherwise — so the caller's revoked-vs-transient split is unchanged by the fan-out.
    """
    ids = user_installation_ids(token)[:INSTALLATIONS_MAX]
    repos, seen = [], set()
    for installation_id in ids:
        for repo in installation_repositories(token, installation_id):
            # Installations live on different accounts, so `full_name` cannot collide across
            # them today. Deduped anyway: the picker keys on it, and a duplicated key is the
            # class of defect that only ever shows up inside somebody else's organisation.
            if repo['full_name'] in seen:
                continue
            seen.add(repo['full_name'])
            repos.append(repo)
    return ids, repos
