"""`login_ok` for an app whose sign-in is an API, and the sign-up for one with no account command.

Many apps have no sign-in form in their HTML: a JavaScript frontend (Next.js on :3000) posts the
login to a backend (Django on :8010), which answers with a session cookie or a token. A plain
request cannot drive the frontend, but it can do what the frontend does: post the login to the
backend, keep what it answers with, and fetch a page or API route only a signed-in person gets.
The frontend and the backend may be one URL or two; both are checked.

`sign_up` is the last way to get a test account, for a project with no account command: the
app's own sign-up, a form or an API. Its answer is not judged (the account may already exist);
the sign-in after it is.

Stdlib only; shared by both planes. Credentials are passed in and never returned.
"""

from __future__ import annotations

import json
import urllib.parse

#: Where a token sits in a sign-in answer, and the scheme it is sent back with.
_TOKEN_KEYS = (
    ('access_token', 'Bearer'),
    ('accessToken', 'Bearer'),
    ('access', 'Bearer'),
    ('token', 'Bearer'),
    ('jwt', 'Bearer'),
    ('id_token', 'Bearer'),
    ('idToken', 'Bearer'),
    ('auth_token', 'Token'),
    ('key', 'Token'),  # Django REST framework's token, dj-rest-auth
)


def _origin(url: str) -> str:
    u = urllib.parse.urlsplit(url)
    return f'{u.scheme}://{u.netloc}'


def csrf_headers(jar, url: str) -> dict:
    """What a browser on that page would send: the CSRF cookie echoed as a header (Django's
    `csrftoken`, Laravel's and Angular's `XSRF-TOKEN`), with the page's own origin."""
    out = {'Referer': url, 'Origin': _origin(url)}
    for cookie in jar:
        if cookie.name == 'csrftoken':
            out['X-CSRFToken'] = cookie.value
        elif cookie.name == 'XSRF-TOKEN':
            out['X-XSRF-TOKEN'] = urllib.parse.unquote(cookie.value)
    return out


def token_header(body: str) -> dict:
    """`{'Authorization': ...}` from a sign-in answer that carries a token, else {}."""
    try:
        data = json.loads(body or '')
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    for layer in (data, *(v for v in data.values() if isinstance(v, dict))):
        for key, scheme in _TOKEN_KEYS:
            value = layer.get(key)
            if isinstance(value, str) and len(value) >= 8:
                return {'Authorization': f'{scheme} {value}'}
    return {}


def login_body(user: str, password: str, user_field: str = '') -> dict:
    """The login as most APIs read it. Without a named field the user goes as both `email` and
    `username`: serializers ignore a key they do not declare."""
    if user_field:
        return {user_field: user, 'password': password}
    return {'email': user, 'username': user, 'password': password}


def post(get, url: str, payload: dict, jar) -> tuple[int, str]:
    """POST `payload` as JSON; an endpoint that refuses JSON (400/403/415) gets it as a form."""
    get(url)  # a GET first hands out the CSRF cookie an API's own page would have
    headers = {**csrf_headers(jar, url), 'Content-Type': 'application/json',
               'Accept': 'application/json'}  # fmt: skip
    status, body = get(url, json.dumps(payload).encode(), headers)
    if status in (400, 403, 415):
        form = {**csrf_headers(jar, url), 'Accept': 'application/json'}
        status, body = get(url, urllib.parse.urlencode(payload).encode(), form)
    return status, body


def api_sign_in(pred, get, jar, user: str, password: str) -> tuple[bool, str, dict]:
    """`(signed_in, detail, headers for the pages behind it)`."""
    status, body = post(get, pred.api_login_url, login_body(user, password, pred.user_field), jar)
    if not 200 <= status < 300:
        return False, f'{pred.api_login_url} refused the test login ({status})', {}
    return True, '', token_header(body)


def sign_up(pred, get, jar, user: str, password: str, form_of, fields_of) -> str:
    """Sign the test login up at `pred.signup_url`; '' or why it could not be reached."""
    status, page = get(pred.signup_url)
    if status >= 500 or status == 0:
        return f'{pred.signup_url} answered {status}'
    form = form_of(page) if status == 200 else None
    if form is not None:
        action = urllib.parse.urljoin(pred.signup_url, form['action'] or pred.signup_url)
        data = urllib.parse.urlencode(fields_of(form, user, password)).encode()
        get(action, data, csrf_headers(jar, pred.signup_url))
        return ''
    body = login_body(user, password, pred.user_field)
    body.update(password1=password, password2=password, password_confirmation=password)
    post(get, pred.signup_url, body, jar)
    return ''
