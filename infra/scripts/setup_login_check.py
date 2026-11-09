#!/usr/bin/env python3
"""Exit 0 only if a real sign-in works. This is the end predicate for this repo.

Creating a row is not evidence that sign-in works, and a 200 from a login *page* is not
either -- the Phase-0 benchmark watched a Next.js app serve 200 at its root while every auth
route 404'd. So this does the whole dance: fetch CSRF, POST the credentials, and require both
a 200 and `email_verified` in the body.

Credentials come from the environment (`VARIC_SETUP_EMAIL` / `VARIC_SETUP_PASSWORD`) and are
never printed, never written to a file, and never passed on a command line.

    python3 infra/scripts/setup_login_check.py [--base-url http://localhost:8001]
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import sys
import urllib.error
import urllib.request


def _opener():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar)), jar


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        '--base-url', default=os.environ.get('VARIC_SETUP_BASE_URL', 'http://localhost:8001')
    )
    args = ap.parse_args()

    email = os.environ.get('VARIC_SETUP_EMAIL', '')
    password = os.environ.get('VARIC_SETUP_PASSWORD', '')
    if not email or not password:
        print('login check: VARIC_SETUP_EMAIL / VARIC_SETUP_PASSWORD are not set', file=sys.stderr)
        return 2

    opener, jar = _opener()
    base = args.base_url.rstrip('/')
    try:
        opener.open(f'{base}/api/devtools/csrf/', timeout=15).read()
    except (urllib.error.URLError, OSError) as exc:
        print(f'login check: could not reach {base} ({type(exc).__name__})', file=sys.stderr)
        return 1

    token = next((c.value for c in jar if c.name == 'csrftoken'), '')
    if not token:
        print('login check: the server did not issue a CSRF cookie', file=sys.stderr)
        return 1

    body = json.dumps({'email': email, 'password': password}).encode()
    req = urllib.request.Request(
        f'{base}/api/devtools/login/',
        data=body,
        method='POST',
        headers={'Content-Type': 'application/json', 'X-CSRFToken': token, 'Referer': f'{base}/'},
    )
    try:
        with opener.open(req, timeout=20) as resp:
            status, text = resp.status, resp.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as exc:
        status = exc.code
        text = (exc.read() or b'').decode('utf-8', 'replace')
    except (urllib.error.URLError, OSError) as exc:
        print(f'login check: the login request failed ({type(exc).__name__})', file=sys.stderr)
        return 1

    if status != 200:
        print(
            f'login check: sign-in answered {status}, not 200 -- the account is wrong',
            file=sys.stderr,
        )
        return 1
    if 'email_verified' not in text:
        print(
            'login check: sign-in answered 200 but the body is not a signed-in session',
            file=sys.stderr,
        )
        return 1
    print('login check: a real sign-in succeeded')
    return 0


if __name__ == '__main__':
    sys.exit(main())
