""" "Connect GitHub", finished by the desktop app.

GitHub's consent page opens in the system browser, which is often signed in to nothing. Rather
than ask for a sign-in there, the callback hands GitHub's answer to the app on the same computer
(`/github/app`, then the app's own `varic://` scheme), and the app posts it here on the session
it already holds.

SESSION-AUTHED, and it decides nothing itself: the same callback runs with that session, so every
guard (the signed state, its 15 minutes, the exact user who started) is the one the browser meets.
Only the shape of the answer differs, because an app cannot follow a redirect meant for a browser.
"""

from urllib.parse import parse_qs, urlsplit

from ninja import Schema

from .api_workflow_github_oauth_callback import _open_in_app_url, github_oauth_callback
from .api_workflow_ns import aw

router = aw.router


class GitHubFinishIn(Schema):
    state: str
    code: str = ''
    installation_id: str = ''
    setup_action: str = ''


class GitHubFinishOut(Schema):
    #: 'done'; 'continue' (open `url` in the browser: GitHub's install page); or 'refused'.
    status: str
    url: str = ''
    #: The callback's reason code for a refusal (`github=error&reason=`).
    reason: str = ''


@router.post('/github/oauth/finish/', response=GitHubFinishOut)
def github_oauth_finish(request, payload: GitHubFinishIn):
    """Complete a Connect GitHub this account started, with what GitHub sent the browser."""
    answer = github_oauth_callback(
        request,
        code=payload.code or None,
        installation_id=payload.installation_id or None,
        setup_action=payload.setup_action or None,
        state=payload.state,
        resumed='1',
    )['Location']
    reason = parse_qs(urlsplit(answer).query).get('reason', [''])[0]
    if reason:
        return {'status': 'refused', 'reason': reason}
    if answer == _open_in_app_url():
        return {'status': 'done'}
    if urlsplit(answer).netloc == 'github.com':
        return {'status': 'continue', 'url': answer}
    # A state minted by the web flow ends on the web app's own page: the grant is stored.
    return {'status': 'done'}
