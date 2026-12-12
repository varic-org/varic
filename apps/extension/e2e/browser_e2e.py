"""Real-browser end-to-end for the extension. NOT run by CI — see the README beside it.

WHY THIS EXISTS. Every bug a human hit while testing this feature was invisible to the 464
unit tests, because all of them were at a seam between pieces that were each fine:

  * the service worker threw at module scope on a bad enum, so no message was ever answered
  * four of the five content-script messages had no sender at all — the whole capture ladder
    was built, wired, and unreachable
  * `customElements` is NULL in a content script's isolated world, so the overlay could not
    mount on any page
  * every CSSStyleRule in current Chrome carries an empty `cssRules` (CSS Nesting), so the
    baseline treated every style rule as a grouping rule and read ZERO declarations — a real
    DevTools edit came back as "nothing changed".
  * `start()` overwrote the held baseline on a second press, so a designer who pressed the
    capture control twice got a diff against their own tweaks instead of against the original

None of those are reachable from Node. This drives a real Chromium with the extension loaded
and clicks the panel's real buttons.

ON THE SIDE PANEL. The UI is now chrome.sidePanel, and Playwright cannot drive the native
panel: it is browser chrome, not page content, and there is no way to click the toolbar
action or read what Chrome renders beside the tab. What IS driven here is everything the
panel actually consists of — the same panel.html, running the same panel.js, opened as a
tab, which is how Chrome loads it into the docked frame too. The two things that stay
unverified by this script are Chrome's own act of docking it and the toolbar click that asks
for it; the binding behind that click is at least asserted through the extension API below.

RUN IT:
    ./.venv/bin/python -m playwright install chromium               # once
    cd apps/extension/e2e/fixture-site && python3 -m http.server 8899 &
    # the local stack on 8002/5175, with http://localhost:8899 claimed by a project, then:
    ./.venv/bin/python apps/extension/e2e/browser_e2e.py
"""

import base64
import json
import os
import pathlib
import sys
import time

import browser_e2e_devtools
import browser_e2e_pick
from e2e_server import SERVER, choose_server
from playwright.sync_api import sync_playwright

EXT = str(pathlib.Path('apps/extension/dist').resolve())
PROFILE = os.environ.get('VARIC_E2E_PROFILE', '/tmp/varic-e2e-profile')

SITE = 'http://localhost:8899/'
APP = SERVER  # the chosen server serves the app too (VARIC_SERVER, e2e_server.py)
# The Varic account the panel signs in as. NOT a token: the panel has no paste-a-token field
# any more, so the credential this script needs is the one a designer actually types, into the
# app, once — and the extension mints its own token off that session.
LOGIN_EMAIL = os.environ.get('VARIC_E2E_EMAIL', 'd@x.com')
LOGIN_PASSWORD = os.environ.get('VARIC_E2E_PASSWORD', 'pw12345!')

# THE BRAND, AS THIS SCRIPT MUST SPELL IT. Both colour checks below read it from here, because
# for months they did not: they asserted #F04C81, the pink this product stopped shipping at the
# rebrand, and a gate asserting a colour that exists nowhere is a gate that cannot fail. That is
# why the pink still on `.mbox--region` and `.grid` survived a rebrand and a palette audit.
# --pick / PALETTE.pick, from apps/extension/src/ui/tokens.ts, pinned to the mock's :root.
ACCENT = (94, 92, 230)
ACCENT_RGB = 'rgb(94, 92, 230)'
# Per-channel, symmetric, and NOT tuned until the number went green. ±30 is the widest window
# that still rejects every colour on the fixture page — #2563eb (Δb 147), #111 (Δg 105),
# #ddd (Δr 160) — and rejects the old pink on the red channel alone (Δr 179). It is wide enough
# to keep the antialiased pixels of a 1.5px dashed edge and narrow enough that "something
# coloured is on screen" cannot pass for "the highlight is drawn in the brand accent".
ACCENT_TOL = 30

ok, fail = [], []


def check(name, cond, detail=''):
    (ok if cond else fail).append(name)
    print(('  PASS  ' if cond else '  FAIL  ') + name + (f'\n          {detail}' if detail else ''))


with sync_playwright() as pw:
    ctx = pw.chromium.launch_persistent_context(
        PROFILE,
        headless=False,
        args=[
            f'--disable-extensions-except={EXT}',
            f'--load-extension={EXT}',
            '--no-first-run',
            '--no-default-browser-check',
        ],
    )
    try:
        # A FRESH profile registers the worker lazily: the first launch can report none for
        # several seconds, and opening a page is what wakes it. Waiting properly is the
        # difference between a real signal and a flaky one.
        sw = None
        warmup = ctx.new_page()
        warmup.goto('about:blank')
        for _ in range(150):
            if ctx.service_workers:
                sw = ctx.service_workers[0]
                break
            time.sleep(0.2)
        warmup.close()
        check('service worker started', sw is not None)
        ext_id = sw.url.split('/')[2]
        choose_server(sw)  # R730: no build has a server; a designer names it once

        # The site tab. Opened FIRST, then the extension talks to it.
        site = ctx.new_page()
        site.on(
            'console',
            lambda m: (
                print(f'  [page] {m.text[:700]}')
                if ('VARIC_DEBUG' in m.text or m.type == 'error')
                else None
            ),
        )
        site.on('pageerror', lambda e: print(f'  [PAGE ERROR] {str(e)[:400]}'))
        site.goto(SITE, wait_until='domcontentloaded')
        site.wait_for_timeout(600)

        # The toolbar action opens the DOCKED panel. Playwright cannot click a toolbar
        # button, so the binding is asserted where it is made instead — through the API the
        # service worker calls at startup. With this unset the button does nothing at all.
        side = sw.evaluate("""async () => {
            try {
                await chrome.sidePanel.setPanelBehavior({openPanelOnActionClick: true})
                const opts = await chrome.sidePanel.getOptions({})
                return {ok: true, path: opts.path}
            } catch (e) { return {err: String(e)} }
        }""")
        check(
            'the toolbar action is bound to the side panel',
            side.get('ok') is True and side.get('path') == 'panel/panel.html',
            json.dumps(side),
        )

        # The panel, as a real page running real panel.js. This is the same document Chrome
        # loads into the docked frame — see the note at the top about what that does and does
        # not prove.
        panel = ctx.new_page()
        panel.goto(f'chrome-extension://{ext_id}/panel/panel.html')
        panel.wait_for_timeout(500)
        # `.nm` CONTAINS the name rather than equalling it: the version chip moved inside it
        # (`Varic Pointer v0.1.0 · LOCAL`), and there are now TWO `.listwrap`s because the panel
        # gained a sessions screen — so the change list's empty state is counted inside
        # `#workScreen`, which is the one this check was ever about.
        # THREE IN THE MODE ROW, two of them pickers: DevTools capture joined it on 2026-08-26,
        # having been a card; Draw left it on 2026-10-13, and Measure merged into Pick the same
        # day (a Shift-click measures). DevTools is in the row and is not a mode — see the
        # `[data-mode]` split below.
        check(
            'the panel renders the mock structure, not a popup',
            'Varic Pointer' in panel.locator('.ph .nm').inner_text()
            and panel.locator('.modes button').count() == 3
            and panel.locator('.modes button[data-mode]').count() == 2
            and panel.locator('#m-measure').count() == 0
            and panel.locator('#workScreen .listwrap .empty').count() == 1,
        )
        check(
            'the panel is the mock paper, #F4F5F9',
            panel.evaluate('() => getComputedStyle(document.body).backgroundColor')
            == 'rgb(244, 242, 237)',
        )

        # SIGN IN THROUGH THE PANEL'S OWN BUTTON. This script used to type VARIC_E2E_TOKEN
        # into `#dev-token` and press `#dev-save` — a field deleted on 2026-08-24 by
        # `57631015 fix(extension): sign-in actually completes, and the token box is gone`,
        # which added connect_e2e.py and left this file pointing at a control that no longer
        # exists. Playwright then raised on the fill and the script DIED THERE, so all
        # eighteen checks below it stopped running entirely. Two of them are the colour checks
        # this repair is about; that is how a pink that no longer exists stayed on screen.
        #
        # SETUP, not the thing under test: the designer is already logged into Varic in this
        # browser. `/extension/connect` sits behind the session guard and a fresh Playwright
        # profile has no cookie where a real one would. Same idiom as site_state_e2e.py.
        boot = ctx.new_page()
        boot.goto(f'{APP}/extension/connect', wait_until='networkidle')
        boot.wait_for_timeout(1500)
        if '/login' in boot.url:
            boot.fill('input[type=email]', LOGIN_EMAIL)
            boot.fill('input[type=password]', LOGIN_PASSWORD)
            boot.click('button:has-text("Sign in")')
            boot.wait_for_timeout(6000)
        boot.close()
        panel.click('#authBtn')
        signed = False
        for _ in range(40):
            panel.wait_for_timeout(500)
            signed = sw.evaluate(
                """async () => {
                const g = await chrome.storage.session.get('varic_extension_token')
                return typeof g.varic_extension_token === 'string'
                    && g.varic_extension_token.length > 0
            }"""
            )
            if signed:
                break
        check('the panel signs itself in through its own button', signed)
        # The worker's connect tab is the active one now; close it so `site` can go back to
        # being the tab the panel resolves.
        for pg in [pg for pg in ctx.pages if '/extension/connect' in pg.url]:
            pg.close()

        # The panel opens on the SESSIONS screen (EXTENSION_SESSIONS_PLAN §2.1). Everything
        # below lives on the work screen, and `inner_text()` reads empty out of a hidden
        # subtree — so go there the way a designer does, through the button that says so.
        panel.click('#markBtn')
        panel.wait_for_timeout(400)
        check(
            'Mark up this page opens the work screen',
            panel.evaluate("() => !document.getElementById('workScreen').hidden"),
        )
        # Build stays disabled with nothing to send — the mock's Build counts its changes.
        check('Build is disabled with an empty list', panel.locator('#build').is_disabled())
        check('mode row enabled after sign-in', not panel.locator('#m-pick').is_disabled())
        # DEVTOOLS CAPTURE IS A BUTTON IN THE MODE ROW (pick, dev, region), and it is idle. It was a card
        # with a Start button until 2026-08-26 — and the panel pressed Start for the designer
        # on every open, freezing the page for 107ms (782ms at 6x CPU) for a feature most
        # sessions never touch. The panel has been open for the whole script by this point.
        check(
            'the mode row carries a control for DevTools capture',
            panel.locator('#m-dev').count() == 1,
        )
        check(
            'it is idle, and says what the next press does',
            panel.locator('#m-dev').inner_text().strip() == 'DevTools'
            and panel.locator('#m-dev').get_attribute('aria-pressed') == 'false',
            panel.locator('#m-dev').inner_text(),
        )
        # ...and unlike the pickers it is not gated on sign-in: capturing needs no account.
        check('the DevTools control is pressable', not panel.locator('#m-dev').is_disabled())

        # Make the SITE the active tab so the panel's tabs.query finds it, as in real use.
        site.bring_to_front()
        panel.wait_for_timeout(200)

        # Arm Pick from the mode row, for real.
        panel.on(
            'console',
            lambda m: (
                print(f'  [panel console:{m.type}] {m.text[:300]}') if m.type == 'error' else None
            ),
        )
        panel.on('pageerror', lambda e: print(f'  [PANEL ERROR] {str(e)[:400]}'))
        panel.evaluate("() => document.getElementById('m-pick').click()")
        panel.wait_for_timeout(1200)
        status = panel.locator('#status').inner_text()
        check(
            'panel reports the overlay armed',
            'Shift-click two to measure' in status,
            f'status={status!r}',
        )
        check(
            'the Pick button is the pressed one, and only it',
            panel.locator('#m-pick').get_attribute('aria-pressed') == 'true'
            and panel.locator('#m-region').get_attribute('aria-pressed') == 'false',
        )
        check(
            'a pressed mode takes the mock accent border',
            panel.evaluate(
                "() => getComputedStyle(document.getElementById('m-pick')).borderTopColor"
            )
            == ACCENT_RGB,
        )

        host = site.evaluate("() => !!document.querySelector('varic-pointer')")
        check('overlay host mounted in the page', host)
        dock = site.evaluate("""() => {
            const h = document.querySelector('varic-pointer');
            if (!h) return 'no host';
            return h.shadowRoot === null ? 'closed-shadow (expected)' : 'OPEN shadow (leak!)';
        }""")
        check('shadow root is CLOSED (page JS cannot reach our UI)', 'closed' in dock, dock)

        # ---- REAL CAPTURE WORK, through the page ----
        # Pick a CTA button: hover then click, the way a designer does.
        # RAW pointer, not locator.click(): our hit layer deliberately intercepts pointer
        # events so it can capture a click before the page sees it, and Playwright's
        # actionability check correctly refuses to click "through" it. A real pointer lands
        # on the hit layer, which is exactly the path being tested.
        box = site.locator('[data-testid="cta-team"]').bounding_box()
        cx, cy = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
        site.mouse.move(cx, cy)
        site.wait_for_timeout(500)
        hovered = site.evaluate("() => !!document.querySelector('varic-pointer')")
        check('hit layer is receiving pointer events', hovered)
        # THE HIGHLIGHT, IN PIXELS. The overlay mounts in a CLOSED shadow root, so no page
        # script can read its computed styles — which is the property that keeps a customer's
        # JavaScript out of our UI, and it applies to this test too. What is left is what the
        # designer sees: take a real screenshot of the hovered element and count how much of
        # the brand #5E5CE6 is on the edge. Decoded in the panel page, which is a normal
        # document with a canvas, because the venv here has no image library.
        pad = 6
        # The highlight follows the pointer on a rAF loop, so the frame right after a
        # mouse.move can still be the previous one — this failed once in five runs before the
        # settle. A screenshot race that fails 20% of the time is worse than no check: it
        # trains people to re-run until it is green.
        site.wait_for_timeout(400)
        shot = site.screenshot(
            clip={
                'x': max(box['x'] - pad, 0),
                'y': max(box['y'] - pad, 0),
                'width': box['width'] + pad * 2,
                'height': box['height'] + pad * 2,
            }
        )
        accent = panel.evaluate(
            """async ([b64, rgb, tol]) => {
                const img = new Image()
                img.src = 'data:image/png;base64,' + b64
                await img.decode()
                const c = new OffscreenCanvas(img.width, img.height)
                const x = c.getContext('2d')
                x.drawImage(img, 0, 0)
                const d = x.getImageData(0, 0, img.width, img.height).data
                let hits = 0
                for (let i = 0; i < d.length; i += 4) {
                    if (Math.abs(d[i] - rgb[0]) < tol && Math.abs(d[i+1] - rgb[1]) < tol
                        && Math.abs(d[i+2] - rgb[2]) < tol) hits++
                }
                return hits
            }""",
            [base64.b64encode(shot).decode(), list(ACCENT), ACCENT_TOL],
        )
        check(
            'the highlight is drawn in the brand accent', accent > 40, f'{accent} matching pixels'
        )

        site.mouse.click(cx, cy)
        site.wait_for_timeout(900)
        after_pick = site.evaluate("() => !!document.querySelector('varic-pointer')")
        check('overlay survives a click on the page', after_pick)

        # THE MERGED PICK JOURNEY, in a sibling for the same reason the DevTools one is: click
        # to change, Shift-click to measure, the refusal over unsaved steps, the drag handle.
        # The click above left a pick popover open; Esc closes it and leaves Pick armed.
        site.keyboard.press('Escape')
        site.wait_for_timeout(300)
        browser_e2e_pick.run(ctx, panel, site, sw, check)

        # THE DEVTOOLS JOURNEY, in a sibling: this script hit the 500-line ceiling when the
        # capture control moved into the mode row and its checks grew teeth. See the module
        # docstring for why it is a helper and not a tenth suite.
        page_recording = browser_e2e_devtools.run(panel, site, sw, check)

        # The change list is the panel's whole reason to be docked: it must show what the
        # page actually holds, not what the panel remembers asking for. Read WITHOUT focusing
        # the panel — a real side panel is never the active tab, and this one is only a tab
        # because Playwright cannot open the docked frame. Focusing it would make the panel
        # itself the active tab and point its own tabs.query at the wrong document.
        panel.wait_for_timeout(800)
        rows = panel.locator('.listwrap .item').count()
        check('the change list shows the captured changes', rows > 0, f'{rows} rows')
        check(
            'Build counts what it is about to send',
            'Build' in panel.locator('#build').inner_text()
            and not panel.locator('#build').is_disabled(),
            panel.locator('#build').inner_text(),
        )
        # Press Build for real.
        panel.evaluate("() => document.getElementById('build').click()")
        panel.wait_for_timeout(2500)
        status = panel.locator('#status').inner_text()
        check('Build reports Accepted', 'Accepted' in status, f'status={status!r}')
        print('\n  panel said:', status)

        # L6: A SENT BUILD ENDS THE RECORDING, and says so rather than changing state silently.
        # The page still carries the designer's tweaks and so does the pull request, so a
        # capture after this would re-report `21px -> 33px` on top of a PR that already has it.
        check(
            'the sent build says the DevTools recording ended',
            'recording ended with this build' in status,
            f'status={status!r}',
        )
        ended = page_recording()
        check(
            'and the page really let the baseline go',
            ended.get('recording') is False,
            json.dumps(ended),
        )
        check(
            'the button is back to offering a fresh baseline',
            panel.locator('#m-dev').inner_text().strip() == 'DevTools'
            and panel.locator('#m-dev').get_attribute('aria-pressed') == 'false',
            panel.locator('#m-dev').inner_text(),
        )

        site.screenshot(path=os.environ.get('VARIC_E2E_SHOT', '/tmp/varic-e2e-overlay.png'))
    finally:
        ctx.close()

print(f'\n  {len(ok)} passed, {len(fail)} failed')
if fail:
    print('  FAILED: ' + '; '.join(fail))
sys.exit(1 if fail else 0)
