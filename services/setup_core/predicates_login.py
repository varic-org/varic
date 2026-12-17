"""`login_ok`: sign in with the run's test login and prove a page PAST the login (R439 §7).

An app whose first screen is a login is not proven by reaching the login screen -- that is the
one page that works with the whole backend dead. So the check does what a person would: open the
login page, fill the form it serves (its CSRF token included -- Django's
`csrfmiddlewaretoken`, Rails' `authenticity_token`, a `<meta name="csrf-token">`), post it with
the cookies it was handed, then fetch `then_url` and require `contains` there and no password
field (a failed sign-in lands back on the form).

A login page with no form in its HTML is rendered by JavaScript, which a plain request cannot
sign in to: the check passes on the page answering and says the run is PARTIAL -- it checked the
login page, not what is behind it. The same on a box, whose probe cannot hold a session yet.

Stdlib only; shared by both planes. The credentials are read from `env` by NAME and never appear
in what this returns.
"""

from __future__ import annotations

import html as html_lib
import http.client
import http.cookiejar
import re
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from setup_core import predicates_login_api as api

USER_ENV = 'SETUP_TEST_USER'
PASS_ENV = 'SETUP_TEST_PASSWORD'

CLIENT_RENDERED = 'the login page is rendered by JavaScript; checked the login page only'
ON_THE_BOX = 'the box cannot sign in to the app yet; checked the login page only'

_CSRF_META = re.compile(r'<meta[^>]+name=["\']csrf-token["\'][^>]+content=["\']([^"\']+)', re.I)
_USERISH = re.compile(r'user|email|login|name|identifier', re.I)


class _Forms(HTMLParser):
    """Every `<form>` and its `<input>`s, in order."""

    def __init__(self):
        super().__init__()
        self.forms: list = []
        self._in = False

    def handle_starttag(self, tag, attrs):
        a = {k: v or '' for k, v in attrs}
        if tag == 'form':
            self.forms.append({'action': a.get('action', ''), 'inputs': []})
            self._in = True
        elif tag == 'input' and self._in:
            self.forms[-1]['inputs'].append(a)

    def handle_endtag(self, tag):
        if tag == 'form':
            self._in = False


def has_password_field(html: str) -> bool:
    return bool(re.search(r'<input[^>]+type=["\']?password', html or '', re.I))


def _login_form(html: str) -> dict | None:
    parser = _Forms()
    parser.feed(html or '')
    for form in parser.forms:
        if any(i.get('type', '').lower() == 'password' for i in form['inputs']):
            return form
    return None


def _fields(form: dict, user: str, password: str) -> dict:
    """The form's own fields (hidden CSRF tokens included), with the login filled in."""
    out: dict = {}
    user_set = False
    for i in form['inputs']:
        name, kind = i.get('name', ''), i.get('type', 'text').lower()
        if not name or kind in ('submit', 'button', 'checkbox', 'radio', 'file'):
            continue
        if kind == 'password':
            out[name] = password
        elif not user_set and kind in ('text', 'email') and _USERISH.search(name):
            out[name] = user
            user_set = True
        else:
            out[name] = i.get('value', '')
    return out


class _OwnHost(http.cookiejar.DefaultCookiePolicy):
    """A cookie the app set for its own host goes back to that host. The stock policy treats a
    dotless `Domain=localhost` as some other site and never returns it -- which is the CSRF
    cookie of a Django app whose settings name the cookie domain, so every sign-in was a 403."""

    @staticmethod
    def _own(domain: str, request) -> bool:
        host = (urllib.parse.urlsplit(request.full_url).hostname or '').lower()
        return bool(host) and (domain or '').lstrip('.').lower() == host

    def set_ok_domain(self, cookie, request):
        return self._own(cookie.domain, request) or super().set_ok_domain(cookie, request)

    def return_ok_domain(self, cookie, request):
        return self._own(cookie.domain, request) or super().return_ok_domain(cookie, request)

    def domain_return_ok(self, domain, request):
        return self._own(domain, request) or super().domain_return_ok(domain, request)


def why_unanswered(exc: BaseException) -> str:
    """How a request failed, in the words that say what to fix: `URLError` alone hid whether
    the port was refused, the name did not resolve or the read timed out."""
    reason = getattr(exc, 'reason', None) or exc
    said = str(reason).strip()
    return (
        f'{type(exc).__name__}: {said}'
        if said and said != type(exc).__name__
        else type(exc).__name__
    )


def _in_the_box(pred, fetch) -> tuple[bool, str, str]:
    """The box's own probe asks, INSIDE the container: `localhost` from this process is the
    host's, where a caged app is not published -- the check failed with URLError while the
    page answered 200 in the container. No redirects are followed there, so a 3xx from the app
    url (to its login) is it answering."""
    from setup_core.predicates import Unanswered

    try:
        if pred.app_url:
            status, _ = fetch(pred.app_url, pred.timeout_s)
            if status >= 400:
                return False, f'the app at {pred.app_url} answered {status}', ''
        if pred.login_url:
            status, _ = fetch(pred.login_url, pred.timeout_s)
            if status != 200:
                return False, f'{pred.login_url} answered {status}, not the login page', ''
    except Unanswered as exc:
        where = pred.login_url or pred.app_url or pred.api_login_url
        return False, f'{where} did not answer ({exc})', ''
    where = pred.login_url or pred.api_login_url
    return True, f'{where} answered ({ON_THE_BOX})', ON_THE_BOX


def login_ok(
    pred, env: dict, *, contained: bool = False, fetch=None, run=None
) -> tuple[bool, str, str]:
    """`(passed, detail, partial_why)`. `fetch` is the box's in-container probe
    (`predicates.evaluate`); with it, only the pages are checked, from inside the box."""
    user = str(env.get(pred.user_env or USER_ENV) or '')
    password = str(env.get(pred.pass_env or PASS_ENV) or '')
    if not user or not password:
        return (
            False,
            (
                f'no test login is saved ({pred.user_env or USER_ENV} / '
                f'{pred.pass_env or PASS_ENV}): make one with make_test_login'
            ),
            '',
        )
    if contained and run is not None:
        # The whole sign-in, inside the container (`predicates_login_box`); an image with no
        # python3 to run it falls back to checking the login page.
        from setup_core import predicates_login_box

        got = predicates_login_box.sign_in(pred, run)
        if got is not None:
            return got
    if contained and fetch is not None:
        return _in_the_box(pred, fetch)
    jar = http.cookiejar.CookieJar(policy=_OwnHost())
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    #: Where the last request ended up, after the app's own redirects.
    landed = {'url': ''}

    def get(url: str, data: bytes | None = None, headers=None) -> tuple[int, str]:
        req = urllib.request.Request(url, data=data, headers=headers or {})
        try:
            with opener.open(req, timeout=pred.timeout_s) as resp:
                landed['url'] = resp.geturl()
                return resp.status, resp.read(262144).decode('utf-8', 'replace')
        except urllib.error.HTTPError as exc:
            landed['url'] = exc.geturl() or url
            return exc.code, (exc.read(65536) or b'').decode('utf-8', 'replace')

    try:
        if pred.app_url:
            status, _ = get(pred.app_url)
            if status != 200:
                return False, f'the app at {pred.app_url} answered {status}', ''
        if pred.login_url:
            status, page = get(pred.login_url)
            if status != 200:
                return False, f'{pred.login_url} answered {status}, not the login page', ''
        else:
            page = ''
        form = _login_form(page)
        if contained or (form is None and not pred.api_login_url):
            why = ON_THE_BOX if contained else CLIENT_RENDERED
            where = pred.login_url or pred.api_login_url
            return True, f'{where} answered ({why})', why
        if _public(pred):
            return (
                False,
                f'{pred.then_url} answers with {pred.contains!r} to someone who is not signed '
                'in, so it proves nothing past the login: check a page only a signed-in '
                'person gets',
                '',
            )
        if pred.signup_url:
            api.sign_up(pred, get, jar, user, password, _login_form, _fields)
        auth: dict = {}
        if pred.api_login_url:
            ok, why, auth = api.api_sign_in(pred, get, jar, user, password)
            if not ok:
                return False, why, ''
        else:
            headers = {'Referer': pred.login_url}
            meta = _CSRF_META.search(page)
            if meta:
                headers['X-CSRF-Token'] = meta.group(1)
            action = urllib.parse.urljoin(pred.login_url, form['action'] or pred.login_url)
            body = urllib.parse.urlencode(_fields(form, user, password)).encode()
            _, answer = get(action, body, headers)
            if has_password_field(answer):
                # The app put its sign-in form back: it refused the login. Its own words say why
                # ("The team you're trying to access is inactive"), which is what to fix.
                said = form_error(answer)
                return (
                    False,
                    f'{pred.login_url} refused the test login: it showed the sign-in form again'
                    + (f' saying "{said}"' if said else ''),
                    '',
                )
        status, page = get(pred.then_url, None, auth)
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as exc:
        where = pred.login_url or pred.api_login_url
        return False, f'{where} did not answer ({why_unanswered(exc)})', ''
    if status != 200 and not has_password_field(page):
        # Signed in and sent somewhere that does not answer: the page is at fault, not the login.
        on = landed['url'] if landed['url'] and landed['url'] != pred.then_url else ''
        return (
            False,
            f'signed in as the test login, but {pred.then_url} '
            + (f'sent it on to {on}, which answered {status}' if on else f'answered {status}')
            + ': the sign-in worked and that page is not being served',
            '',
        )
    if has_password_field(page) or status != 200:
        return (
            False,
            (
                f'the sign-in did not take: {pred.then_url} answered {status} with the login '
                'form again'
            ),
            '',
        )
    if pred.contains not in page:
        return (
            False,
            (f'signed in, and {pred.then_url} answered 200 but does not contain {pred.contains!r}'),
            '',
        )
    return True, f'signed in as the test login; {pred.then_url} contains {pred.contains!r}', ''


#: An element whose class names an error, with words in it: what a sign-in form says is wrong.
_ERROR = re.compile(
    r'<(?:li|p|div|span|ul)[^>]*class="[^"]*(?:error|alert|invalid)[^"]*"[^>]*>\s*'
    r'(?:<li>\s*)?([^<]{3,200}?)\s*<',
    re.IGNORECASE,
)


def form_error(html: str) -> str:
    """The first error message a re-shown sign-in form carries, or ''."""
    for m in _ERROR.finditer(html or ''):
        text = html_lib.unescape(' '.join(m.group(1).split()))
        if text:
            return text
    return ''


def _public(pred) -> bool:
    """The page answers the same to nobody: it proves nothing past the login (a frontend's
    public shell, a landing page)."""
    try:
        with urllib.request.urlopen(pred.then_url, timeout=pred.timeout_s) as resp:  # noqa: S310
            public = resp.read(262144).decode('utf-8', 'replace')
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
        return False
    return pred.contains in public and not has_password_field(public)


class _Hold(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ARG002
        return None


_LOGIN_PATH = re.compile(r'log-?in|sign-?in|auth|session', re.I)


def login_wall(url: str, fetch=None) -> str:
    """Why `url` is a login page and not the app, or ''. A redirect to a login path, or a page
    that asks for a password. `fetch` is a box's in-container probe: it sees the body only."""
    try:
        if fetch is not None:
            _status, body = fetch(url, 10.0)
            return f'{url} serves a login form' if has_password_field(body) else ''
        opener = urllib.request.build_opener(_Hold())
        try:
            with opener.open(urllib.request.Request(url), timeout=10.0) as resp:
                body = resp.read(262144).decode('utf-8', 'replace')
        except urllib.error.HTTPError as exc:
            where = exc.headers.get('Location') or ''
            if 300 <= exc.code < 400 and _LOGIN_PATH.search(where):
                return f'{url} redirects to a login page ({where})'
            return ''
    except Exception:  # noqa: BLE001 -- nothing answered: the end check says so already
        return ''
    return f'{url} serves a login form' if has_password_field(body) else ''
