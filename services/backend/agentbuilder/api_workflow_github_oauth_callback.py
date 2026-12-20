""" "Connect GitHub", the callback: what the browser comes back to (plan §6, slice 1).

Its own module rather than more of `api_workflow_github_oauth.py`: that one is session-authed,
MINTS the signed state and answers JSON with three door URLs; this one is `auth=None`, trusts
the signed state instead of a session, and only ever answers `HttpResponseRedirect`. Two
different auth postures and two different return types is the seam. `router` IS
api_workflow.py's router — importing this module is what REGISTERS this route, and
api_workflow.py's import order is the registration order.

This slice writes ONE row: `devtools.GitHubAccount`. It links nothing to a project and
lists no repositories — those are slices 2-4.

**THE ONE GITHUB APP SETTING THIS MODULE CANNOT WORK WITHOUT: "Request user authorization
(OAuth) during installation", ON.** It is a checkbox on the App's own settings page, it is
not readable from here, and nothing in this repo can assert it — so it is written down
instead.

With it ON, the install page authorizes on the way through, so the install leg comes back
carrying a `code` and completes like any other callback. With it OFF, that leg arrives with
`installation_id` and `setup_action=install` and NO code: this module answers
`_back('error', 'missing_code')`, and because a `reason` is set `_back` deliberately skips
the desktop `/open` bounce (a desktop failure is read on `/github/return`) — so the app never
comes forward and the user reads an error over an identity that connected perfectly.

WHICH PRESSES DEPEND ON IT, precisely — an earlier draft of this block got the history
backwards and it is worth stating correctly. Before 2026-09-21 `url` WAS the install page,
so every first press already needed that setting; the dependency is not new and the exposure
did not widen. What changed is which leg carries it: `url` is now `authorize_url`, which needs
no such checkbox, and only the CHAINED install leg does. Narrower than before, and still the
ordinary path for anyone with no installation yet. If first connects start reporting
`missing_code`, read the checkbox before reading this code.
"""

import logging

from devtools.models import GitHubAccount

from .api_workflow_github_oauth import _SALT
from .api_workflow_ns import aw

router = aw.router
logger = logging.getLogger('varic.agentbuilder')


def _spa_url(path, query=''):
    """A page of the hosted web app, by path — the origin is never spelled here.

    It comes off `GITHUB_OAUTH_SUCCESS_URL`: the web app is where that already points, per
    environment, and a hardcoded host would send uat's callback to prod's app.
    """
    from urllib.parse import urlsplit

    from django.conf import settings

    parts = urlsplit(settings.GITHUB_OAUTH_SUCCESS_URL)
    url = f'{parts.scheme}://{parts.netloc}{path}'
    return f'{url}?{query}' if query else url


def _open_in_app_url():
    """The web `/open` interstitial — the hand-off back into the DESKTOP APP.

    A GitHub App callback can only name ONE registered URL, and it is a public one, so a
    desktop-initiated install completes here and the browser is handed on to `/open`, which
    fires `varic://open` (`apps/frontend/src/utils/openInApp.ts`). This module names no
    scheme of its own: a second `varic://` literal in a second language is how the two drift.

    ALWAYS BARE, project or not. It used to name the project (`twin=…&tab=integrations`), and
    a named return reloads or dismisses the app's cloud view — the very page that started this
    trip and the only holder of its `connect_id`. A bare `varic://open` only brings the window
    forward, and that page's own poll is what reads the grant.
    """
    return _spa_url('/open')


def _desktop_flag(state):
    """Whether a state that could not be USED still says the flow began in the desktop app.

    For the exits that run before the state is trusted (GitHub's own `error=`) or after it is
    refused for age. BEST EFFORT, and only off a signature that verifies: the flag picks which
    of our own error pages the browser reads the reason on and nothing else, so an expired
    state may still answer it — but a forged or absent one answers False, and the web redirect
    stands exactly as it did.
    """
    from django.core import signing

    try:
        return bool(signing.loads(state or '', salt=_SALT).get('desktop'))
    except Exception:
        return False


def _installation_for(installation_id, token):
    """`(installation_id_or_None, probe_ok)` — which installation this grant lists repositories
    from, and whether GitHub actually answered the question.

    THE AUTHORIZE ENDPOINT SENDS NO `installation_id`, which is the price of Connect no
    longer dead-ending: `login/oauth/authorize` answers about a USER and knows nothing about
    installations. So the id is read from the redirect when the INSTALL path produced one,
    and otherwise ASKED FOR — `GET /user/installations`, the same question the pending
    re-probe asks (`api_workflow_github_repos._promote_pending`), through the same helper.
    One way of asking, so the two cannot come to disagree about what "installed" means.

    NONE IS A REAL ANSWER, not a failure: a user who authorized us but has installed the App
    nowhere has a working token and no repositories to list. That row is stored `connected`
    with a null installation, which `_granted` already serves as `incomplete` — the state
    written for exactly this shape, with `install_url` now its way out.

    A FAILED PROBE ALSO LANDS ON `None`, deliberately — AND THAT IS WHY THERE IS A SECOND
    VALUE. The covenant used to be one word ("None"), and it was read by two callers who need
    opposite things from it:

      THE ROW WRITE keeps the collapse, because for storage the two really are one thing. An
      installation we could not read and an installation that is not there both mean "this row
      lists nothing", both store `connected` with a null id, and both serve as `incomplete` —
      which re-probes on the next read and on the install trip. GitHub having a bad minute must
      not lose a grant it minted seconds ago, and it does not.

      THE CHAIN DECISION cannot have it. Sending a browser on to the install page is only right
      for a grant we KNOW reaches nothing; a failed probe knows nothing. This flow generates its
      own rate pressure (every poll tick is up to nine github.com calls), so a 429 here is
      ordinary — and a user who already has the App installed, chained onward to
      `select_target` for an account that already has it, gets github.com's installation
      SETTINGS page and no redirect back. That is the precise dead end the third turn of this
      module exists to remove, re-entered through the back door by an outage.

    So the two are handed over apart. `probe_ok` is False only when GitHub refused to answer;
    an empty list is a successful probe and reads True.
    """
    from .github_app import user_installation_ids

    if (installation_id or '').isdigit():
        return int(installation_id), True
    try:
        ids = user_installation_ids(token)
    except Exception as exc:
        logger.warning('[github-oauth] installation probe failed: %s', exc)
        return None, False
    # The FIRST, and there is only one to have: a user-to-server token sees this App's
    # installations only, and this row is one person's identity.
    return (ids[0] if ids else None), True


@router.get('/github/oauth/callback/', auth=None)
def github_oauth_callback(
    request,
    code: str = None,
    installation_id: str = None,
    setup_action: str = None,
    state: str = None,
    error: str = None,
    resumed: str = None,
):
    """GitHub redirects the browser here after the install. auth=None — trust comes from
    the SIGNED state minted by `start`, not from the session, so it survives the
    cross-site redirect. Always returns the browser to the app; never 500s into it."""
    from urllib.parse import urlencode

    from django.conf import settings
    from django.core import signing
    from django.http import HttpResponseRedirect

    from .github_app import authenticated_user, install_url, oauth_exchange

    def _back(status, reason='', project_id=None, desktop=False):
        """Every exit lands here. `reason` is a short opaque code — never a token, code
        or state — logged server-side and echoed so the app can say WHICH guard refused.
        The Slack module learned this the expensive way: seven failures collapsing into
        one bare `?slack=error` made "why can't I connect?" unanswerable without a
        database session.

        A DESKTOP flow leaves through `/open` instead — but only on a settled answer.
        `?github=error&reason=` is the web page's vocabulary and the deep-link parser drops
        both keys, so bouncing a failure into the app would raise a window that says nothing
        while the browser it came from sits on "Opening varic…". The reason is worth more
        than the hand-off, and the user is looking straight at it.

        A DESKTOP FAILURE IS READ ON `/github/return`, a page outside every gate. The browser
        here is the SYSTEM one, and the web URL (`/devtools/projects`) sits behind
        `RequireDesktopApp`: there it folds into `/get-varic` and the reason is dropped on
        the way. No `project_id` rides along — that page opens nothing."""
        if reason:
            logger.warning('[github-oauth] refused: %s', reason)
        if desktop and reason:
            return HttpResponseRedirect(_spa_url('/github/return', f'github=error&reason={reason}'))
        if desktop:
            return HttpResponseRedirect(_open_in_app_url())
        q = f'?github={status}'
        if reason:
            q += f'&reason={reason}'
        if project_id:
            q += f'&project_id={project_id}'
        return HttpResponseRedirect(f'{settings.GITHUB_OAUTH_SUCCESS_URL}{q}')

    if error:
        return _back('error', 'github_denied', desktop=_desktop_flag(state))
    if not state:
        return _back('error', 'missing_state')
    try:
        data = signing.loads(state, salt=_SALT, max_age=900)  # 15-min CSRF window
    except signing.SignatureExpired:
        return _back('error', 'expired_state', desktop=_desktop_flag(state))
    except signing.BadSignature:
        return _back('error', 'bad_state')
    project_id = data.get('project_id')
    # Signed by `start`, never read off this request: this endpoint is auth=None and arrives
    # by redirect, so its own query is whatever the last hop wrote.
    desktop = bool(data.get('desktop'))
    if data.get('install_only'):
        # Varic was put on a repository (`devtools.varic_github.install_page`). That connects
        # nobody: no code is spent and nothing is written, so no session is asked for either.
        return HttpResponseRedirect(_open_in_app_url())
    connect_id = data.get('connect_id') or ''
    # THE TERMINATION GUARD for the install chain at the bottom of this module, and the reason it
    # is a signed field rather than an inference. The install page can HONESTLY end with nothing
    # installed — the user closes it, or picks no account — and that answer is final, not another
    # trip. Inferring "chain again" from an empty probe would bounce the browser between
    # github.com and here for as long as the user kept declining. This flag ends it after exactly
    # one extra leg. `.get` because a state minted before this shipped has no such key, and falsy
    # is the right reading of it: that trip behaves like a first leg.
    #
    # IT IS NOT WHAT STOPS A FAILED PROBE CHAINING — that is `probe_ok` at the chain itself. The
    # flag bounds the LOOP; `probe_ok` is what keeps the FIRST hop from being wrong, and a first
    # hop into `select_target` for an already-installed account is a dead end, not a retry.
    chained = bool(data.get('chained'))

    # Bind COMPLETION to the actor who started it. The session cookie rides GitHub's
    # top-level (SameSite=Lax) redirect, so request.user is whoever clicked —
    # AuthenticationMiddleware populates it even though this endpoint is auth=None. This
    # closes state fixation: a victim's valid state, replayed by a different actor or
    # anonymously, is rejected.
    #
    # Slack's equivalent guard asks for WORKSPACE ACCESS because a Slack install belongs
    # to a project. This one is exact-user, and the narrowing is not an oversight: a
    # GitHub token acts AS A PERSON (plan §4), so the row it lands on is a specific
    # human's identity. A colleague completing it would attribute their grant to someone
    # else's account — which is precisely the thing per-user scope exists to prevent.
    #
    # AN ANONYMOUS DESKTOP ARRIVAL IS SENT TO SIGN IN, NOT REFUSED. The hosted pages inside
    # the desktop app open GitHub in the SYSTEM browser, which shares no cookie with the app
    # and is often signed in to nothing — so on that plane "anonymous" is the ordinary shape
    # of the initiator's own browser, not a replay. `/github/finish` sits behind the session
    # gate, bounces through the hosted sign-in, and sends this same request back.
    #
    # WHY THAT IS SAFE: it goes AROUND nothing. The detour is a redirect and no more — no
    # exchange (GitHub's `code` is single-use and stays unspent), no row, and the state is
    # forwarded as it arrived, never re-signed, so the 15-minute window is still the
    # initiator's. The resumed request re-enters at the top and meets this same guard, now
    # with a session to compare: the initiator passes, anybody else is refused below. Only
    # the PRESENT keys of a fixed four are forwarded — this query is whatever the last hop
    # wrote.
    #
    # `resumed` IS UNSIGNED ON PURPOSE. All it can do is make this endpoint STRICTER: set, an
    # anonymous arrival is refused instead of detoured, which is what stops a loop when the
    # sign-in did not hold. Forging it buys a refusal; stripping it buys one more trip
    # through a sign-in page.
    #
    # WHEN THE APP CAN FINISH IT (`handoff`), NOBODY SIGNS IN: the same four keys go to
    # `/github/app`, which hands them to the app on this computer, and the app posts them on its
    # own session. That holds for a browser signed in as somebody else too. A stranger's browser
    # gains nothing: it opens the stranger's app, whose account meets the same guard.
    initiator = request.user.is_authenticated and request.user.id == data.get('user_id')
    if desktop and not resumed and not initiator:
        handoff = bool(data.get('handoff'))
        if handoff or not request.user.is_authenticated:
            forward = {
                'code': code,
                'installation_id': installation_id,
                'setup_action': setup_action,
                'state': state,
            }
            page = '/github/app' if handoff else '/github/finish'
            return HttpResponseRedirect(
                _spa_url(page, urlencode({k: v for k, v in forward.items() if v}))
            )
    if not request.user.is_authenticated:
        return _back('error', 'not_the_initiator', project_id, desktop)
    if request.user.id != data.get('user_id'):
        return _back('error', 'not_the_initiator', project_id, desktop)

    if setup_action == 'request':
        # An org install a non-admin requested: GitHub created NO installation and minted
        # NO token, and may never — the admin has to approve. It must never read as
        # connected (plan §8 R-1); a globally "connected" badge over a grant that does not
        # exist is a lie the runner discovers at clone time.
        #
        # NO ORGANISATION IS STORED, because GitHub does not send one. This redirect carries
        # `setup_action` and the `state` we minted and nothing else — no account, no login,
        # not even a request id — and the installation whose account could be read is exactly
        # what does not exist until an admin approves. So the surface's pending sentence stays
        # generic ("an admin has to approve Varic") rather than naming a company we guessed;
        # the alternative is an App-JWT call about a record GitHub has not created.
        #
        # THE BLANK-LOGIN ROW, and no other. GitHub names nobody in this redirect, so the
        # grant being waited on is the user's ONE unnamed one (the model's uniqueness makes
        # that literal). An already-connected `@you` row is therefore not even reachable
        # from here, let alone downgraded — requesting an org install does not revoke the
        # personal identity somebody already granted.
        # ONE `connect_id`, ONE ROW — and a chained leg is what made that worth enforcing.
        #
        # `connect_id` answers exactly one question: *which grant did the round trip I started
        # produce*. It is the create wizard's ONLY handle, because no project exists yet to
        # resolve a grant from. Since the callback chains, ONE round trip can reach here twice:
        # leg 1 writes a CONNECTED row with a live token under this id, then leg 2 offers
        # `select_target`, the user picks an org they do not administer, and GitHub answers
        # `setup_action=request`. Stamping the id here too puts two rows under one handle — and
        # `_account_by_connect` (`api_workflow_github_repos.py`) is `.first()` under
        # `Meta.ordering = ['-created_at']`, so the NEWEST wins: this blank pending row. The
        # wizard would then read `pending` with no login, `link-repo` would resolve to the same
        # row, and the identity the user actually connected would be invisible to the surface
        # that connected it.
        #
        # FIXED HERE RATHER THAN IN THE RESOLVER, deliberately. `_account_by_connect` serves
        # three routes and its contract — "the row this trip stamped" — is worth keeping literal;
        # teaching it to rank statuses would hide a two-row write behind a tie-break instead of
        # not making one.
        #
        # WHAT HAPPENS TO THE ORG REQUEST, stated honestly because the first draft of this
        # comment promised a listing that does not exist. Every read of a GitHubAccount goes
        # through `_surface_account` (by `connect_id`, else by project) or `github_token.py`
        # (by `connect_id`), so a row with a blank `connect_id` and no project link is reachable
        # by NOTHING and "an admin has to approve Varic" is displayed nowhere. It is not lost —
        # the next Connect press finds `taken` False and re-stamps this same row — but until
        # then it is invisible. That is strictly better than the two-row state it replaces,
        # where the surface answered with a tokenless row; it is not good, and a place to say
        # "waiting on an admin" is owed.
        #
        # The blank-login row being CONNECTED already (a leg whose `/user` lookup failed) is the
        # same row, not a second one, so nothing is skipped that was not already stored.
        taken = GitHubAccount.objects.filter(
            user=request.user, connect_id=connect_id, status=GitHubAccount.Status.CONNECTED
        ).exists()
        stamp = '' if taken else connect_id
        acct, created = GitHubAccount.objects.get_or_create(
            user=request.user,
            account_login='',
            defaults={'status': GitHubAccount.Status.PENDING, 'connect_id': stamp},
        )
        if not created:
            if stamp:
                acct.connect_id = stamp
            if acct.status != GitHubAccount.Status.CONNECTED:
                acct.status = GitHubAccount.Status.PENDING
            acct.save(update_fields=['status', 'connect_id', 'updated_at'])
        # THE USER TOKEN IS KEPT, and it is what makes the wait checkable. GitHub sends `code`
        # alongside `setup_action=request` when the App asks for user authorization during
        # install, and `GET /github/repos/` spends it on `GET /user/installations` to find out
        # whether an admin has approved yet (`_promote_pending`). Discarding it left `Check
        # again` re-reading a stored string, which is a button that cannot succeed.
        #
        # BEST EFFORT: the install request is real whatever GitHub says about the code, so an
        # exchange failure keeps the pending row rather than losing the record of it. The
        # status is untouched either way — a token proves who the user is, never that an
        # installation exists.
        if code:
            try:
                acct.token = oauth_exchange(code)['access_token']
                acct.save(update_fields=['token_enc', 'updated_at'])
            except Exception as exc:
                logger.warning('[github-oauth] pending token exchange failed: %s', exc)
        return _back('pending', project_id=project_id, desktop=desktop)

    if not code:
        return _back('error', 'missing_code', project_id, desktop)
    try:
        tok = oauth_exchange(code)
    except Exception as exc:  # network, JSON, or GitHub's own error slug — redirect, never 500
        logger.warning('[github-oauth] token exchange failed: %s', exc)
        return _back('error', 'exchange_failed', project_id, desktop)

    login, account_type = '', ''
    try:
        who = authenticated_user(tok['access_token'])
        login, account_type = who.get('login') or '', who.get('type') or ''
    except Exception as exc:
        # The token is real — GitHub minted it seconds ago — so a failed /user lookup is
        # not a reason to throw the grant away. Store it and show no login rather than
        # refuse a connection the user completed.
        logger.warning('[github-oauth] /user lookup failed: %s', exc)

    # KEYED ON THE GITHUB ACCOUNT, not on the user. Re-authorizing `@you` refreshes the row
    # that is already `@you`; authorizing a DIFFERENT account creates a second row beside it,
    # which is the whole of D2's multi-account half. A `login` we could not read shares the
    # one unnamed row with a pending org request — see the model's uniqueness note.
    acct, _ = GitHubAccount.objects.get_or_create(user=request.user, account_login=login)
    acct.installation_id, probe_ok = _installation_for(installation_id, tok['access_token'])
    acct.account_type = account_type
    acct.status = GitHubAccount.Status.CONNECTED
    acct.connect_id = connect_id
    acct.token = tok['access_token']
    acct.save()

    # THE SECOND LEG: identity landed, now go and grant repositories.
    #
    # This is the moment the one-press connect is actually delivered. `url` is the authorize
    # door, which answers about a USER and grants nothing — so a first-time connect lands here
    # with a working token and `installation_id is None`, which `_granted` serves as
    # `incomplete`. Left alone that is a person who pressed Connect, watched a browser flash,
    # and got a row telling them to press a second button they have to find.
    #
    # THE PREDICATE IS ALREADY COMPUTED, and that is why this costs nothing. `_installation_for`
    # above is literally the question "does this token reach any installation", asked at the one
    # moment a token exists. So the chain is one `if` over an answer we already hold — zero extra
    # calls to github.com.
    #
    # `probe_ok` IS HALF THAT PREDICATE, and leaving it out was a bug for exactly one shape.
    # `_installation_for` collapses "probed empty" and "probe failed" into one `None` on purpose
    # (see its docstring) — correct for the ROW, wrong here. Only a KNOWN-empty grant has
    # anything to install. A user who already has the App, whose probe hit a 429, chained onward
    # to `select_target` for an account that already has it, gets github.com's installation
    # SETTINGS page and no redirect back: the dead end this whole change exists to remove,
    # re-entered by way of a bad minute at GitHub. Without the chain that outage ended at
    # `incomplete`, which self-heals on the next page load — a strictly better answer than
    # stranding someone on github.com, and the one this keeps.
    #
    # RE-SIGNED, NEVER REUSED. `max_age` is 900s counted from `start`, and the user has already
    # spent part of it on GitHub's consent screen; `select_target` is precisely where a person
    # pauses to read which account they are picking. Re-signing resets that clock. It carries the
    # same `user_id` (so the initiator binding still holds), the same `project_id` and `desktop`
    # (so the return trip still lands where it started), and the same `connect_id` (so both legs
    # name ONE grant — a second id would be a second identity as far as every surface is
    # concerned). `chained` is the only field that changes.
    #
    # A BLANK SLUG FALLS THROUGH instead of chaining. `install_url('')` builds
    # `https://github.com/apps//installations/select_target`, which 404s — a worse answer than
    # `incomplete`, which at least has a working door on it. `start` now refuses a blank slug
    # outright, but this endpoint is `auth=None` and reached by redirect: it can be completing a
    # state minted before the setting was cleared, so it checks for itself.
    if acct.installation_id is None and probe_ok and not chained and settings.GITHUB_APP_SLUG:
        onward = signing.dumps(
            {
                'user_id': data.get('user_id'),
                'project_id': project_id,
                'desktop': desktop,
                'handoff': bool(data.get('handoff')),
                'connect_id': connect_id,
                'chained': True,
            },
            salt=_SALT,
        )
        return HttpResponseRedirect(install_url(onward))
    return _back('connected', project_id=project_id, desktop=desktop)
