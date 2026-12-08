"""The whole sign-in round trip, with NO token pasted anywhere.

VARIC_E2E_API names the API the HARNESS itself calls (default http://localhost:8002); the
extension's own base is baked at build time and is not changed by it.
"""

import os
import pathlib
import sys
import time

from e2e_server import choose_server
from playwright.sync_api import sync_playwright

EXT = str(pathlib.Path('apps/extension/dist').resolve())
API = os.environ.get('VARIC_E2E_API', 'http://localhost:8002')
ok, fail = [], []


def check(n, c, d=''):
    (ok if c else fail).append(n)
    print(('  PASS  ' if c else '  FAIL  ') + n + (f'\n          {d}' if d else ''))


def plain(text):
    """innerText with the typographic apostrophe folded to ASCII, so a check reads the way
    the sentence does ("didn't") and still matches the &rsquo; the page renders."""
    return (text or '').replace('\u2019', "'")


with sync_playwright() as pw:
    ctx = pw.chromium.launch_persistent_context(
        '/tmp/varic-connect-e2e',
        headless=False,
        args=[
            f'--disable-extensions-except={EXT}',
            f'--load-extension={EXT}',
            '--no-first-run',
            '--no-default-browser-check',
        ],
    )
    try:
        sw = None
        w = ctx.new_page()
        w.goto('about:blank')
        for _ in range(150):
            if ctx.service_workers:
                sw = ctx.service_workers[0]
                break
            time.sleep(0.2)
        w.close()
        choose_server(sw)  # R730: no build has a server; a designer names it once
        if sw is None:
            raise SystemExit('no worker')

        # Start genuinely signed out.
        sw.evaluate(
            "async () => chrome.storage.session.remove(['varic_extension_token','varic_account'])"
        )
        before = sw.evaluate(
            "async () => (await chrome.storage.session.get('varic_extension_token')).varic_extension_token ?? null"
        )
        check('starts with no token', before is None, str(before))

        # The connect page, visited the way the extension opens it. Not logged in yet, so
        # this must bounce through /login and come back.
        p = ctx.new_page()
        p.goto('http://localhost:5175/extension/connect', wait_until='networkidle')
        p.wait_for_timeout(1500)
        # A FRESH profile bounces to login; a warm one is already in. Both are valid states
        # for this flow, so the test handles either rather than depending on profile history.
        if '/login' in p.url:
            check('an unauthenticated visit bounces to login', True, p.url)
            p.fill('input[type=email]', 'd@x.com')
            p.fill('input[type=password]', 'pw12345!')
            p.click('button:has-text("Sign in")')
            p.wait_for_timeout(6000)
        else:
            check(
                'an already-signed-in visit goes straight through',
                '/extension/connect' in p.url,
                p.url,
            )
            p.wait_for_timeout(3000)
        # SELF-CLEANING. Every run mints a token and the account has a hard cap, so a suite
        # that does not clean up passes ten times and then fails forever with a 409 — which
        # is the product being right and the harness being wrong. Revoked from the PAGE, so
        # it goes through the same session and CSRF path a human would.
        revoked = p.evaluate(
            """async (API) => {
            const list = await fetch(API + '/api/devtools/extension/tokens/', {credentials: 'include'})
            if (!list.ok) return 'could not list: ' + list.status
            const rows = await list.json()
            const csrf = document.cookie.split('; ').find(c => c.startsWith('csrftoken='))?.split('=')[1]
            let n = 0
            for (const r of rows) {
                const d = await fetch(API + '/api/devtools/extension/tokens/' + r.id + '/',
                    {method: 'DELETE', credentials: 'include', headers: {'X-CSRFToken': csrf}})
                if (d.ok) n++
            }
            return n
        }""",
            API,
        )
        print(f'   revoked {revoked} pre-existing token(s) so this run is repeatable')
        p.goto('http://localhost:5175/extension/connect', wait_until='networkidle')
        p.wait_for_timeout(3500)

        check('and lands back on the connect page', '/extension/connect' in p.url, p.url)
        # "CONNECTED" MEANS THE EXTENSION ANSWERED. The page used to say so the instant it had
        # posted; now it waits for the content script's ack (R245), and the substring that
        # used to pass here — any "connected" — would also match the failure copy's absence
        # of it. The exact chip, and NOT the unanswered heading.
        body = plain(p.inner_text('body'))
        check(
            'the page reports it connected — because the extension answered',
            'Extension connected' in body and "didn't pick it up" not in body,
            body[:300],
        )
        # AND IT STAYS. This page is the way into the desktop app now, so it must neither
        # close nor navigate itself away once it has said connected. (The worker's habit of
        # closing ITS tab is guarded in site_state_e2e.py — this tab is the script's own.)
        p.wait_for_timeout(3000)
        still = not p.is_closed()
        obtn = p.locator('button:has-text("Open varic")').count() if still else 0
        check(
            'and 3s later it is still open, with an Open varic button',
            still and obtn > 0,
            f'closed={not still} url={p.url if still else "-"} Open varic buttons={obtn}',
        )

        # THE POINT: the extension now holds a token nobody pasted.
        after = sw.evaluate("""async () => {
            const g = await chrome.storage.session.get(['varic_extension_token','varic_account'])
            return {has: typeof g.varic_extension_token === 'string' && g.varic_extension_token.length > 0,
                    account: g.varic_account ?? null}
        }""")
        check(
            'the extension received a token with nothing pasted',
            after.get('has') is True,
            str(after),
        )

        # And it actually works against the API.
        live = sw.evaluate(
            """async (api) => {
            const g = await chrome.storage.session.get('varic_extension_token')
            const r = await fetch(api + '/api/devtools/extension/whoami/',
                {headers: {Authorization: 'Bearer ' + g.varic_extension_token}})
            return r.status
        }""",
            API,
        )
        check('the received token authenticates', live == 200, f'whoami => {live}')
    finally:
        ctx.close()
print(f'\n{len(ok)} passed, {len(fail)} failed')
if fail:
    print('FAILED: ' + ', '.join(fail))
    sys.exit(1)
