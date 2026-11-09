"""The web is the bridge — and it has to be honest WITHOUT the extension, in a real Chromium.

WHY THIS EXISTS. Every other script in this directory loads the extension, so every page they
read has a content script standing behind it. The two pages this change touches are exactly
the ones a designer reaches when that is NOT true: `/extension/connect` in a profile where
Varic Pointer is missing or switched off, and `/open` on a machine where nothing answers
`varic://`. Before this change the connect page said "Extension connected" the instant it had
posted — a page reporting a hand-off nobody received (R245). This is the ack gate read from
the outside: no extension, no "connected".

NO EXTENSION IS LOADED, ON PURPOSE. A plain headless Chromium with no `--load-extension` is
the state under test, and `varic://` has no handler in it, so what `/open` shows is its own
fallback — the destination line at once, Download once the settle window has passed. Nothing
here claims the app opened; a page cannot know that (R244), and the check is that it does
not pretend to.

EVERY PAINT IS KEPT, not just the last one. A single read at 6s would pass a connect page
that said "connected" for three seconds and then changed its mind; the claim is that it
NEVER said so, so the body is polled and every distinct rendering goes into the evidence.

RUN IT with the local stack on 8002/5175 — the cloud-build shape (no injected API base), so
/open fires the scheme instead of redirecting into /devtools — and a python that has
playwright + chromium installed:
    python apps/extension/e2e/handoff_e2e.py
No profile dir: a fresh context every run, so a stale session cannot make the gate pass.
"""

import sys
import time

from playwright.sync_api import sync_playwright

APP = 'http://localhost:5175'
ok, fail = [], []


def check(n, c, d=''):
    (ok if c else fail).append(n)
    print(('  PASS  ' if c else '  FAIL  ') + n + (f'\n          {d}' if d else ''))


def plain(text):
    """innerText with the typographic apostrophe folded to ASCII, so a check reads the way
    the sentence does ("didn't") and still matches the &rsquo; the page renders."""
    return (text or '').replace('’', "'")


def body(page):
    return plain(page.inner_text('body'))


def watch(page, ms, step=250):
    """Every distinct rendering of the body over `ms`, in order. See the docstring."""
    seen = []
    deadline = time.monotonic() + ms / 1000
    while True:
        b = body(page)
        if not seen or seen[-1] != b:
            seen.append(b)
        if time.monotonic() >= deadline:
            return seen
        page.wait_for_timeout(step)


def until(page, text, ms, step=100):
    """True the moment `text` renders, within `ms` — a deadline on a condition, not a sleep."""
    deadline = time.monotonic() + ms / 1000
    while time.monotonic() < deadline:
        if text in body(page):
            return True
        page.wait_for_timeout(step)
    return text in body(page)


def buttons(page, label):
    return page.locator(f'button:has-text("{label}")').count()


with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True)
    ctx = browser.new_context()
    page = ctx.new_page()
    errors = []
    page.on(
        'pageerror',
        lambda e: (errors.append(str(e)[:220]), print(f'   [PAGE ERROR] {str(e)[:220]}')),
    )
    try:
        # ---- sign in: SETUP, not the thing under test ----------------------------------
        # `/extension/connect` sits behind the session guard; the mint it makes is
        # session-authenticated. The gate below is about what the page says AFTER a
        # successful mint, so the session has to be real.
        page.goto(f'{APP}/login', wait_until='networkidle')
        page.wait_for_timeout(800)
        page.fill('input[type=email]', 'd@x.com')
        page.fill('input[type=password]', 'pw12345!')
        page.click('button:has-text("Sign in")')
        try:
            page.wait_for_url(lambda u: '/login' not in u, timeout=15000)
        except Exception:
            pass
        check('signing in leaves /login', '/login' not in page.url, page.url)

        # ---- 0. THE SIGNED-IN LANDING (R243 v3) ----------------------------------------
        # /get-varic offers Open varic ABOVE Download, fires only on the press, and admits
        # nothing opened after the settle window — the same honesty as /open, minus a
        # destination. No handler answers in this Chromium, so the press must settle.
        page.goto(f'{APP}/get-varic', wait_until='domcontentloaded')
        page.wait_for_timeout(800)
        landing = page.inner_text('body')
        opens = page.locator('button:has-text("Open varic")').count()
        check(
            '/get-varic offers Open varic and Download varic',
            opens == 1 and 'Download varic' in landing and 'Nothing opened?' not in landing,
            f'Open varic buttons={opens}; body {landing[:200]!r}',
        )
        page.click('button:has-text("Open varic")')
        page.wait_for_timeout(2600)
        landing = page.inner_text('body')
        check(
            'and after an unanswered press it admits nothing opened',
            'Nothing opened?' in landing,
            landing[:300],
        )

        # ---- 1. THE ACK GATE ----------------------------------------------------------
        page.goto(f'{APP}/extension/connect', wait_until='domcontentloaded')
        seen = watch(page, 6000)
        last = seen[-1] if seen else ''
        check(
            'with no extension, the connect page NEVER says "Extension connected"',
            not any('Extension connected' in b for b in seen),
            f'{len(seen)} rendering(s); last: {last[:300]!r}',
        )
        check(
            'and by 6s it says Varic Pointer did not pick it up',
            "didn't pick it up" in last,
            f'last rendering: {last[:300]!r}',
        )
        page.click('button:has-text("Try again")')
        check(
            'Try again mints afresh — "Connecting the extension" is back within 1s',
            until(page, 'Connecting the extension', 1000, 50),
            body(page)[:300],
        )
        check(
            'and, still unanswered, it says so again within 6s',
            until(page, "didn't pick it up", 6000),
            body(page)[:300],
        )

        # ---- 2. /open WITH A RUN ------------------------------------------------------
        page.goto(f'{APP}/open?project_id=1&tab=workflows&run=42', wait_until='domcontentloaded')
        found = until(page, 'Taking you to Workflows, run #42', 2000)
        check(
            '/open names the run it is taking you to, and offers Open varic',
            found and buttons(page, 'Open varic') > 0,
            f'Open varic buttons={buttons(page, "Open varic")}; body {body(page)[:300]!r}',
        )
        page.wait_for_timeout(2600)
        check(
            'and after the settle window it admits nothing opened and offers the download',
            'Still here?' in body(page) and buttons(page, 'Download varic') > 0,
            f'Download varic buttons={buttons(page, "Download varic")}; body {body(page)[:300]!r}',
        )

        # ---- 2b. /open KEYED BY A TWIN — a LOCAL-plane build (round 2) -----------------
        # The extension links a local build as `twin=<cloud project id>`, never `project_id`
        # (docs/private/EXTENSION_HANDOFF_PLAN.md, Round 2). The page forwards the query verbatim and
        # names the run; resolving the twin is the desktop's job, so the same fallback applies.
        page.goto(f'{APP}/open?twin=33&tab=workflows&run=42', wait_until='domcontentloaded')
        found = until(page, 'Taking you to Workflows, run #42.', 2000)
        check(
            '/open keyed by twin names the run it is taking you to, and offers Open varic',
            found and buttons(page, 'Open varic') > 0,
            f'Open varic buttons={buttons(page, "Open varic")}; body {body(page)[:300]!r}',
        )
        page.wait_for_timeout(2600)
        check(
            'and after the settle window it admits nothing opened and offers the download',
            'Still here?' in body(page) and buttons(page, 'Download varic') > 0,
            f'Download varic buttons={buttons(page, "Download varic")}; body {body(page)[:300]!r}',
        )
        # A MALFORMED twin is the desktop parser's problem, not the page's: it forwards and
        # the parser drops the key. The page must still render — the run line, the button,
        # and no error thrown on the way.
        errors.clear()
        page.goto(f'{APP}/open?twin=abc&tab=workflows&run=42', wait_until='domcontentloaded')
        found = until(page, 'Taking you to Workflows, run #42.', 2000)
        check(
            'a malformed twin does not take the page down — the run line still renders',
            found and buttons(page, 'Open varic') > 0 and errors == [],
            f'errors={errors}; body {body(page)[:300]!r}',
        )

        # ---- 3. /open WITH THE SITE-ORIGINS ASK ---------------------------------------
        page.goto(
            f'{APP}/open?tab=settings&section=siteorigins&origin=https%3A%2F%2Fshop.example.com',
            wait_until='domcontentloaded',
        )
        found = until(page, 'Site origins', 2000)
        check(
            '/open carries the Site-origins ask, with the origin decoded and readable',
            found and 'https://shop.example.com' in body(page),
            body(page)[:300],
        )

        # ---- 4. BARE /open ------------------------------------------------------------
        page.goto(f'{APP}/open', wait_until='domcontentloaded')
        found = until(page, 'Opening varic', 2000)
        b = body(page)
        check(
            'a bare /open says it is opening varic and names no destination',
            found and 'Taking you to' not in b,
            b[:300],
        )
    finally:
        ctx.close()
        browser.close()

print(f'\n{len(ok)} passed, {len(fail)} failed')
if fail:
    print('FAILED: ' + ', '.join(fail))
    sys.exit(1)
