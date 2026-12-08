"""Which project owns this tab — read off the RENDERED PANEL, in a real Chromium.

WHY THIS EXISTS. `Project not connected` is provably in `dist/panel/panel.js`, and the
route string `github.com` still sat in that slot on screen. Grepping the bundle
answered a question nobody had: whether the string was COMPILED, not whether it RENDERS.
Every assertion here reads `#project` and `#dest` out of a live panel document, so a build
that ships the string and never paints it fails.

THE FIRST CHECK IS THE BUILD ITSELF. The version chip must say `LOCAL`; if Chrome is running
some other copy of `dist/`, that alone explains the whole report and every check under it
would be measuring the wrong artifact. It fails first and loudly, before anything else.

PREREQUISITES (the harness's standing ones, plus one):
    cd apps/extension/e2e/fixture-site && python3 -m http.server 8899 &   # the CLAIMED origin
    the local stack on 8002/5175, with http://localhost:8899 claimed by a project
This file starts its own server on 8900 — the UNCLAIMED origin — because "an origin no
project has claimed" is the state under test and cannot be borrowed from a fixture that is
claimed by definition.

The panel is opened as a TAB and the SITE tab is kept active, which is the whole harness's
idiom: a docked panel belongs to the active tab and that is what `tabs.query({active:true})`
resolves. Playwright cannot drive Chrome's docked frame; the document is the same one.

THE TOKEN IS MINTED THROUGH THE CONNECT PAGE, not pasted — the same round trip connect_e2e.py
drives. It has to be a REAL token here and not a seeded string: check 4 asserts the panel
names the repo the live API says owns the claimed origin, and the only way that name reaches
the panel is a 200 from `/api/devtools/extension/site/`, which a fake token cannot produce.

THE SIGN-IN TAB IS READ, NOT JUST CLOSED. The worker used to close it the moment the token
landed; it is now the page that opens or downloads the desktop app, so a tab that vanished is
the regression. And Connect on an unclaimed origin NO LONGER OPENS A TAB (D-A9, 2026-09-04):
it opens the project picker in the panel, and the one control that still leaves is that
sheet's own `Create a project` row. Both halves are driven here — the sheet is read off the
live document, and the tab the Create row opens is followed to `/open`. Nothing answers
`varic://` in this Chromium, so what is asserted there is the page's own honesty — the
destination line at once, Download once the settle window has passed.

VARIC_E2E_API names the API the HARNESS itself calls (default http://localhost:8002); the
extension's own base is baked at build time and is not changed by it.
"""

import http.server
import os
import pathlib
import socketserver
import sys
import threading
import time

from e2e_server import choose_server
from playwright.sync_api import sync_playwright
from site_state_picker import drive_attach, drive_picker
from site_state_wildcard import drive_wildcard

EXT = str(pathlib.Path('apps/extension/dist').resolve())
FIXTURE = pathlib.Path('apps/extension/e2e/fixture-site').resolve()
CLAIMED = 'http://localhost:8899/'
# NOT in the project's claimed origins, which is the point. Served from the same fixture so
# the two states differ in exactly one variable: who owns the origin.
UNCLAIMED = 'http://localhost:8900/'
API = os.environ.get('VARIC_E2E_API', 'http://localhost:8002')
APP = 'http://localhost:5175'

ok, fail = [], []


def check(n, c, d=''):
    (ok if c else fail).append(n)
    print(('  PASS  ' if c else '  FAIL  ') + n + (f'\n          {d}' if d else ''))


def plain(text):
    """innerText with the typographic apostrophe folded to ASCII, so a check reads the way
    the sentence does ("didn't") and still matches the &rsquo; the page renders."""
    return (text or '').replace('\u2019', "'")


class Quiet(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(FIXTURE), **kw)

    def log_message(self, *a):
        pass


def serve_unclaimed():
    """The 8900 fixture, in-process. Self-contained because it is the state under test."""
    socketserver.TCPServer.allow_reuse_address = True
    srv = socketserver.TCPServer(('127.0.0.1', 8900), Quiet)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# What the panel actually renders in the one slot this feature owns, plus the evidence a
# human would need to argue with it: the computed colour, the button, the raw text.
PROBE = """() => {
  const p = document.getElementById('project')
  const d = document.getElementById('dest')
  const v = document.getElementById('ver')
  const a = document.getElementById('authBtn')
  const btn = p && p.querySelector('button[data-site-act]')
  // The card's own affordance, and the control it must no longer be shaped like. A button
  // that is present but full-bleed and solid is the shape that was objected to, so the
  // geometry is read, not just the existence.
  const dbtn = d && d.querySelector('button[data-site-act]')
  const build = document.getElementById('build')
  const box = (e) => { const r = e.getBoundingClientRect()
    return {w: Math.round(r.width), h: Math.round(r.height)} }
  const cs = p ? getComputedStyle(p) : null
  return {
    ver: v ? v.textContent : null,
    projectHTML: p ? p.innerHTML : null,
    projectText: p ? p.innerText : null,
    dataSite: p ? p.getAttribute('data-site') : null,
    projectColor: cs ? cs.color : null,
    authText: a ? a.textContent : null,
    authBg: a ? getComputedStyle(a).backgroundColor : null,
    destText: d ? d.innerText : null,
    btnText: btn ? btn.textContent : null,
    btnAct: btn ? btn.getAttribute('data-site-act') : null,
    btnDisabled: btn ? !!btn.disabled : null,
    // Clickable means on screen with real area, not merely present in the markup.
    btnBox: btn ? box(btn) : null,
    destBtnText: dbtn ? dbtn.textContent : null,
    destBtnAct: dbtn ? dbtn.getAttribute('data-site-act') : null,
    destBtnDisabled: dbtn ? !!dbtn.disabled : null,
    destBtnBox: dbtn ? box(dbtn) : null,
    destBtnBg: dbtn ? getComputedStyle(dbtn).backgroundColor : null,
    destCardBox: d ? box(d) : null,
    buildBox: build ? box(build) : null,
    buildBg: build ? getComputedStyle(build).backgroundColor : null,
    bodyText: document.body.innerText,
  }
}"""


def settle(panel, site, sw, ms=2600):
    """Point the panel at the site tab and let it repaint.

    SITE ACTIVE FIRST, then a nudge. Opening the panel as a tab made IT active, so its own
    refresh would resolve a tab with no content script. A docked panel never changes which
    tab is active, so `draft-changed` stands in for the broadcast the page sends.
    """
    site.bring_to_front()
    panel.wait_for_timeout(500)
    sw.evaluate(
        "async () => { try { await chrome.runtime.sendMessage({kind:'draft-changed'}) } catch (e) {} }"
    )
    panel.wait_for_timeout(ms)
    return panel.evaluate(PROBE)


def dump(label, s):
    print(f'\n   --- {label} ---')
    print(f'   #project data-site = {s["dataSite"]}')
    print(f'   #project innerHTML = {s["projectHTML"]}')
    print(f'   #project color     = {s["projectColor"]}')
    print(f'   #ver               = {s["ver"]}')
    print(f'   .auth text / bg    = {s["authText"]!r} / {s["authBg"]}')
    print(f'   #dest              = {(s["destText"] or "")[:120]!r}')


srv = serve_unclaimed()
with sync_playwright() as pw:
    ctx = pw.chromium.launch_persistent_context(
        '/tmp/varic-site-state-e2e',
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
        if sw is None:
            raise SystemExit('no service worker')
        ext_id = sw.url.split('/')[2]
        choose_server(sw)  # R730: no build has a server; a designer names it once

        # ---- 1. THE BUILD UNDER TEST -------------------------------------------------
        # Start signed out so check 2 measures a state and not a leftover.
        sw.evaluate(
            "async () => chrome.storage.session.remove(['varic_extension_token','varic_account'])"
        )
        site = ctx.new_page()
        site.goto(CLAIMED, wait_until='domcontentloaded')
        site.wait_for_timeout(700)
        panel = ctx.new_page()
        panel.on('pageerror', lambda e: print(f'   [PANEL ERROR] {str(e)[:220]}'))
        panel.goto(f'chrome-extension://{ext_id}/panel/panel.html')
        panel.wait_for_timeout(1200)

        s = settle(panel, site, sw)
        dump('SIGNED OUT (tab on the claimed origin)', s)
        # FAILS FIRST AND LOUDLY. Every check below is about a specific build; if Chrome is
        # running a different copy of dist/ they are all measuring the wrong thing, and
        # that by itself is the reported defect.
        check(
            'the panel under test is THIS build — the chip says LOCAL',
            'LOCAL' in (s['ver'] or ''),
            f'#ver rendered {s["ver"]!r}; expected "v0.1.0 · LOCAL". '
            'A different dist/ is loaded, or the build did not carry a lane.',
        )

        # ---- 2. SIGNED OUT -----------------------------------------------------------
        check(
            'signed out, the header line reads "Not signed in"',
            (s['projectText'] or '').strip() == 'Not signed in',
            f'#project rendered {s["projectText"]!r}',
        )
        check(
            'and no placeholder project is named while signed out',
            'fernway' not in (s['bodyText'] or '').lower(),
            (s['bodyText'] or '')[:200],
        )

        # ---- sign in, through the PANEL'S OWN BUTTON ---------------------------------
        # SETUP, not the thing under test: the designer is already logged into Varic in this
        # browser. That is the ordinary state — `/extension/connect` sits behind the session
        # guard, and a fresh Playwright profile has no cookie where a real one would.
        boot = ctx.new_page()
        boot.goto(f'{APP}/extension/connect', wait_until='networkidle')
        boot.wait_for_timeout(1500)
        if '/login' in boot.url:
            boot.fill('input[type=email]', 'd@x.com')
            boot.fill('input[type=password]', 'pw12345!')
            boot.click('button:has-text("Sign in")')
            boot.wait_for_timeout(6000)
        boot.close()
        # Signed out again, so the button below does the real work rather than finding a
        # token the setup left lying around.
        sw.evaluate(
            "async () => chrome.storage.session.remove(['varic_extension_token','varic_account'])"
        )

        # THE REAL PATH. `toggleAuth` asks the worker to sign in, the worker opens the connect
        # tab and polls, and only then does the panel call `refreshAuth`. Driving the button
        # rather than seeding storage is what makes the states below reachable at all — see
        # the note printed at the end about what happens when the token arrives any other way.
        #
        # RELOAD BEFORE PRESSING, AND CHECK THE LABEL. The clear above went straight into
        # chrome.storage.session behind the panel's back, and the boot tab's hand-off may have
        # repainted the header as signed in meanwhile. `#authBtn` reads "Sign in" signed out
        # and the ACCOUNT signed in — where it signs you OUT (branch_pick_probe.sign_in). A
        # press on the wrong spelling 401s every check below under a name not its own.
        panel.reload()
        panel.wait_for_timeout(1200)
        label = panel.evaluate("() => document.getElementById('authBtn')?.innerText.trim()")
        if label != 'Sign in':
            raise SystemExit(f'#authBtn reads {label!r}, not "Sign in" — refusing to press it')
        panel.click('#authBtn')
        token = {}
        for _ in range(40):
            panel.wait_for_timeout(500)
            token = sw.evaluate("""async () => {
                const g = await chrome.storage.session.get(['varic_extension_token','varic_account'])
                return {has: typeof g.varic_extension_token === 'string' && g.varic_extension_token.length > 0,
                        account: g.varic_account ?? null}
            }""")
            if token.get('has'):
                break
        check(
            'the panel signs itself in — nothing pasted, no token seeded',
            token.get('has') is True,
            f'{token} — the sign-in did not land, so checks 3 and 4 cannot mean anything',
        )
        live = sw.evaluate(
            """async () => {
            const g = await chrome.storage.session.get('varic_extension_token')
            const r = await fetch('%s/api/devtools/extension/whoami/',
                {headers: {Authorization: 'Bearer ' + g.varic_extension_token}})
            return r.status
        }"""
            % API
        )
        check(
            'and the token it received authenticates against the live API',
            live == 200,
            f'whoami => {live}',
        )
        # THE TAB THE WORKER OPENED IS STILL THERE — and says so. signIn.ts used to close it
        # the instant the token landed; now it is where the designer opens or downloads the
        # desktop app. Read 3s AFTER the token, so the ack has had every chance to paint and a
        # tab closed late is caught too. Then closed here, so `site` is the tab the panel
        # resolves again.
        panel.wait_for_timeout(3000)
        conn = [pg for pg in ctx.pages if '/extension/connect' in pg.url]
        cb = plain(conn[0].inner_text('body')) if conn else ''
        cbtn = conn[0].locator('button:has-text("Open varic")').count() if conn else 0
        check(
            'the sign-in tab is STILL OPEN 3s after the token landed',
            len(conn) > 0,
            f'no /extension/connect page left — open: {[pg.url for pg in ctx.pages]}',
        )
        check(
            'and it says "Extension connected", with an Open varic button',
            'Extension connected' in cb and cbtn > 0,
            f'Open varic buttons={cbtn}; body {cb[:300]!r}',
        )
        check(
            'and does NOT say the extension failed to pick it up',
            "didn't pick it up" not in cb,
            cb[:300],
        )
        for pg in conn:
            pg.close()

        # ---- 3. SIGNED IN, UNCLAIMED ORIGIN ------------------------------------------
        site.goto(UNCLAIMED, wait_until='domcontentloaded')
        site.wait_for_timeout(900)
        u = settle(panel, site, sw, 3200)
        dump('SIGNED IN, UNCLAIMED ORIGIN (localhost:8900)', u)
        check(
            'an unclaimed origin says "Project not connected"',
            'Project not connected' in (u['projectText'] or ''),
            f'#project rendered {u["projectText"]!r} (data-site={u["dataSite"]})',
        )
        check(
            'and the state it renders is `unconnected`',
            u['dataSite'] == 'unconnected',
            f'data-site={u["dataSite"]!r}',
        )
        check(
            'a Connect button sits beside it',
            u['btnText'] == 'Connect' and u['btnAct'] == 'connect',
            f'button text={u["btnText"]!r} act={u["btnAct"]!r}',
        )
        check(
            'the Connect button is clickable — enabled, and has real area',
            u['btnDisabled'] is False
            and (u['btnBox'] or {}).get('w', 0) > 0
            and (u['btnBox'] or {}).get('h', 0) > 0,
            f'disabled={u["btnDisabled"]} box={u["btnBox"]}',
        )
        # THE ACTUAL COMPLAINT: `github.com` rendered in this slot. The raw route must
        # not be what an unclaimed origin shows.
        check(
            'the raw route string is NOT in that slot',
            'localhost:8900' not in (u['projectText'] or ''),
            f'#project rendered {u["projectText"]!r} — the route took the line back',
        )
        check(
            'the card is GONE on an unclaimed site, not merely quiet',
            not (u['destText'] or '').strip(),
            f'#dest rendered {(u["destText"] or "")[:160]!r} — the card came back',
        )
        # ON THE MARKING SCREEN, WHERE THE CARD WOULD BE. The panel opens on the sessions
        # list and #dest lives inside the hidden #workScreen, where innerText reads through
        # display:none but every rectangle is 0x0. `Mark up this page` is the one press a
        # designer makes to get here, so it is the press this makes.
        panel.click('#markBtn')
        panel.wait_for_timeout(1200)
        m = panel.evaluate(PROBE)
        # THE CARD IS HIDDEN, NOT AN EMPTY FRAME. `.branch` carries a border, padding and a
        # margin, so an empty string alone leaves a hollow box where the card used to shout —
        # the exact "still visible clutter" the removal was meant to end. Zero height is the
        # only proof that `hidden` is really applied.
        _ch = (m['destCardBox'] or {}).get('h', 0)
        check(
            'and it leaves no empty frame behind — zero height, not a hollow box',
            _ch == 0,
            f'#dest box={m["destCardBox"]} — the element is still taking space',
        )
        # THE OFFER SURVIVED THE REMOVAL. With the card gone the header is the ONLY thing
        # offering the fix, so this is now the single assertion standing between a user
        # and a state that explains nothing and offers nothing.
        check(
            'the header still carries the only Connect control — enabled, with real area',
            m['btnAct'] == 'connect'
            and m['btnDisabled'] is False
            and (m['btnBox'] or {}).get('w', 0) > 0
            and (m['btnBox'] or {}).get('h', 0) > 0,
            f'act={m["btnAct"]!r} disabled={m["btnDisabled"]} box={m["btnBox"]}',
        )
        check(
            'no placeholder project on an unclaimed origin',
            'fernway' not in (u['bodyText'] or '').lower(),
            (u['bodyText'] or '')[:200],
        )
        # AND IT MUST GO SOMEWHERE. A button that is present, enabled and lands on the wrong
        # screen is the same dead end as no button, one click further along — so the press is
        # driven and the tab it opens is read, not assumed.
        #
        # The third act is one surface and lives in its own sibling — see that file's
        # header. `check`/`plain` are passed in so the whole run keeps one tally.
        drive_picker(ctx, panel, UNCLAIMED.rstrip('/'), check=check, plain=plain, app=APP, api=API)
        drive_attach(ctx, panel, UNCLAIMED.rstrip('/'), check=check, app=APP, api=API)
        drive_wildcard(ctx, panel, UNCLAIMED.rstrip('/'), check=check, app=APP, api=API)

        # ---- 4. SIGNED IN, CLAIMED ORIGIN --------------------------------------------
        site.goto(CLAIMED, wait_until='domcontentloaded')
        site.wait_for_timeout(900)
        c = settle(panel, site, sw, 3200)
        dump('SIGNED IN, CLAIMED ORIGIN (localhost:8899)', c)
        check(
            'a claimed origin puts the URL back in the header',
            'localhost:8899' in (c['projectText'] or ''),
            f'#project rendered {c["projectText"]!r} (data-site={c["dataSite"]})',
        )
        check(
            'and the state it renders is `connected`',
            c['dataSite'] == 'connected',
            f'data-site={c["dataSite"]!r}',
        )
        check(
            'no Connect button survives onto a connected site',
            c['btnText'] is None,
            f'a {c["btnText"]!r} button is still in the header',
        )
        # THE ROUND TRIP NO UNIT TEST COVERS: this name exists only in Postgres, and only a
        # 200 from the live endpoint, through a real extension, can put it on this screen.
        # ASKED, NOT ASSUMED: a module constant made this a claim about one person's fixture
        # (branch_pick_probe.live_site records the same lesson) — on any other database the
        # panel was right and the check was wrong.
        owner = sw.evaluate(
            """async ([api, origin]) => {
            const g = await chrome.storage.session.get('varic_extension_token')
            const r = await fetch(api + '/api/devtools/extension/site/?origin=' +
                encodeURIComponent(origin),
                {headers: {Authorization: 'Bearer ' + g.varic_extension_token}})
            const body = r.ok ? await r.json() : {}
            return {status: r.status, repo: body.github_repo || body.project_name || ''}
        }""",
            [API, CLAIMED.rstrip('/')],
        )
        check(
            f'the destination card names the repo the API says owns it ({owner["repo"] or "?"})',
            owner['status'] == 200
            and owner['repo'] != ''
            and owner['repo'] in (c['destText'] or ''),
            f'site => {owner}; #dest rendered {(c["destText"] or "")[:200]!r}',
        )
        check(
            'no placeholder project on a connected origin',
            'fernway' not in (c['bodyText'] or '').lower(),
            (c['bodyText'] or '')[:200],
        )
    finally:
        ctx.close()
        srv.shutdown()

print(f'\n{len(ok)} passed, {len(fail)} failed')
if fail:
    print('FAILED: ' + ', '.join(fail))
    sys.exit(1)
