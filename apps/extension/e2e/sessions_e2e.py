"""The panel's session list, in a real Chromium — the browser pass for EXTENSION_SESSIONS_PLAN.

WHY THIS EXISTS, and it is the same reason `browser_e2e.py` does: every bug a human hit in
this feature was invisible to the unit suite, because each piece was fine on its own. The
suite cannot reach `markingOn()` (contentScript.ts touches `document` at module scope), it
cannot reach the panel's wiring (panel.ts does too), and it has no opinion at all about
whether a real Chrome draws the row.

WHAT IT DRIVES, all of it through real input:
  * a pick on /, typed into the popover's real textarea, committed with Cmd/Ctrl+Enter
  * a same-tab navigation to /demo.html and a second pick — the multi-page case
  * the session row: its auto-name, its mark count, its pages, and an inline rename
  * Build: the spinner, the disabled `Sent to build`, and `Clear all changes` REPLACED
  * the poll: the row moving to its real server status, and the link it ends up carrying
  * THE CLAUSE NO UNIT TEST CAN REACH: a mark made after Build opens a NEW session rather
    than joining a build the server already has

ON THE SIDE PANEL. Playwright cannot drive Chrome's native docked panel — it is browser
chrome, not page content. What runs here is the same panel.html running the same panel.js,
opened as a tab, which is the document Chrome loads into the docked frame. Chrome's own act
of docking is the one thing this cannot prove.

RUN IT:
    cd apps/extension/e2e && python3 -m http.server 8899 &     # the fixture site
    VARIC_E2E_TOKEN=<extension token> \
      ~/.varic-venv/bin/python apps/extension/e2e/sessions_e2e.py
"""

import json
import os
import pathlib
import sys
import time

from e2e_server import choose_server
from playwright.sync_api import sync_playwright

EXT = str(pathlib.Path('apps/extension/dist').resolve())
PROFILE = os.environ.get('VARIC_E2E_PROFILE', '/tmp/varic-sessions-e2e')
TOKEN = os.environ.get('VARIC_E2E_TOKEN', '')
SITE = 'http://localhost:8899/'
DEMO = 'http://localhost:8899/demo.html'
# The mac keyboard commits the popover with Cmd+Enter; everywhere else it is Ctrl.
COMMIT = 'Meta+Enter' if sys.platform == 'darwin' else 'Control+Enter'

if TOKEN == '':
    raise SystemExit('set VARIC_E2E_TOKEN to an extension token for the project owning :8899')

ok, fail = [], []


def check(name, cond, detail=''):
    (ok if cond else fail).append(name)
    print(('  PASS  ' if cond else '  FAIL  ') + name + (f'\n          {detail}' if detail else ''))


def to_work(panel):
    """Onto the marking screen, whichever screen the panel opened on.

    The panel opens on the SESSION LIST once the tab has any history (§2.1), so a script
    that assumed the marking surface would silently drive a hidden screen and report the
    marks missing.
    """
    if not panel.locator('#workScreen').is_visible():
        panel.evaluate("() => document.getElementById('markBtn').click()")
        panel.wait_for_timeout(500)


def arm_pick(panel):
    """Arm Pick, whatever state the row is in.

    `nextMode` makes the mode row a TOGGLE — clicking the armed mode disarms it — and a
    same-tab navigation leaves the PANEL still showing pick armed while the freshly injected
    content script has nothing armed at all. Clicking blind therefore arms or disarms
    depending on history, and a test that guesses wrong marks nothing and reports a product
    bug. Ask the button which it is.
    """
    for _ in range(3):
        if panel.locator('#m-pick').get_attribute('aria-pressed') != 'true':
            panel.evaluate("() => document.getElementById('m-pick').click()")
            panel.wait_for_timeout(700)
        else:
            # Armed per the panel. After a navigation that is a claim about a content script
            # that no longer exists, so re-assert it: off, then on.
            panel.evaluate("() => document.getElementById('m-pick').click()")
            panel.wait_for_timeout(400)
            panel.evaluate("() => document.getElementById('m-pick').click()")
            panel.wait_for_timeout(700)
        if panel.locator('#m-pick').get_attribute('aria-pressed') == 'true':
            return
    raise SystemExit('could not arm Pick')


def pill_of(locator):
    """The pill's word, lowercased — the stylesheet uppercases it, so inner_text is `DRAFT`."""
    return locator.inner_text().strip().lower()


def mark(site, testid, words):
    """One mark, the way a designer makes it: hover, click, type, commit.

    RAW POINTER, never locator.click(): the overlay's hit layer deliberately intercepts
    pointer events so it can see a click before the page does, and Playwright's actionability
    check correctly refuses to click 'through' it. The popover autofocuses its textarea and
    commits on Cmd/Ctrl+Enter (popoverShell.ts) — which is the only way in from here anyway,
    because the overlay lives in a CLOSED shadow root that no script can query.
    """
    box = site.locator(f'[data-testid="{testid}"]').bounding_box()
    site.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    site.wait_for_timeout(400)
    site.mouse.click(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    site.wait_for_timeout(800)
    site.keyboard.type(words, delay=12)
    site.wait_for_timeout(200)
    site.keyboard.press(COMMIT)
    site.wait_for_timeout(900)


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
        sw = None
        warm = ctx.new_page()
        warm.goto('about:blank')
        for _ in range(150):
            if ctx.service_workers:
                sw = ctx.service_workers[0]
                break
            time.sleep(0.2)
        warm.close()
        if sw is None:
            raise SystemExit('no service worker')
        ext_id = sw.url.split('/')[2]
        choose_server(sw)  # R730: no build has a server; a designer names it once

        # Signed in, and nothing remembered from a previous run — the session list is
        # per-tab in chrome.storage.session, and a stale row would make this test lie.
        sw.evaluate(
            """async (token) => {
                const keys = await chrome.storage.session.get(null)
                const stale = Object.keys(keys).filter(k => k.startsWith('varic_sessions_')
                    || k.startsWith('varic_draft_'))
                if (stale.length) await chrome.storage.session.remove(stale)
                await chrome.storage.session.set(
                    {varic_extension_token: token, varic_account: 'd@x.com'})
            }""",
            TOKEN,
        )

        site = ctx.new_page()
        site.on('pageerror', lambda e: print(f'  [PAGE ERROR] {str(e)[:300]}'))
        site.goto(SITE, wait_until='domcontentloaded')
        site.wait_for_timeout(600)

        panel = ctx.new_page()
        panel.on('pageerror', lambda e: print(f'  [PANEL ERROR] {str(e)[:300]}'))
        panel.on(
            'console',
            lambda m: print(f'  [panel {m.type}] {m.text[:300]}') if m.type == 'error' else None,
        )
        panel.goto(f'chrome-extension://{ext_id}/panel/panel.html')
        panel.wait_for_timeout(1200)
        # The auth CONTROL, not the status line: the line is a running commentary and by the
        # time this reads it a draft refresh may already have replaced it with the mark count.
        check(
            'panel loaded signed in',
            panel.locator('#authBtn').get_attribute('data-in') == '1',
            panel.locator('#authBtn').inner_text(),
        )

        # THE FIRST THING ON SCREEN IS THE SESSIONS. Always — including on a tab that has
        # none, which is the state someone is in both times they go looking for the list
        # and do not find it.
        check(
            'the panel opens on the sessions, even with none',
            panel.locator('#listScreen').is_visible()
            and not panel.locator('#workScreen').is_visible(),
        )
        check(
            'an empty list explains what it is for and how long it lasts',
            'No sessions on this tab yet' in panel.locator('#sessions').inner_text()
            and 'as long as the browser is open' in panel.locator('#sessions').inner_text(),
            panel.locator('#sessions').inner_text()[:120],
        )
        check(
            'and it carries the one control that starts marking',
            panel.locator('#markBtn').is_visible(),
        )

        site.bring_to_front()
        panel.wait_for_timeout(200)
        to_work(panel)
        arm_pick(panel)

        # ---- two pages, one session -------------------------------------------------
        mark(site, 'cta-team', 'Get started free')
        panel.wait_for_timeout(700)
        rows = panel.locator('.listwrap .item:not(.ses)').count()
        check('the mark reached the change list', rows == 1, f'{rows} mark rows')

        ses = panel.locator('#workScreen .item.ses')
        check('a session row appeared with the first mark', ses.count() == 1)
        name = panel.locator('#workScreen .item.ses .sname').inner_text()
        check('it is auto-named after the page it began on', name == 'Pricing — Test Co', name)
        check(
            'it is a draft until it is sent',
            pill_of(panel.locator('#workScreen .item.ses .st-pill')) == 'draft',
            panel.locator('#workScreen .item.ses .st-pill').inner_text(),
        )

        site.goto(DEMO, wait_until='domcontentloaded')
        site.wait_for_timeout(900)
        to_work(panel)
        arm_pick(panel)
        mark(site, 'cta-book', 'Book a walkthrough')
        panel.wait_for_timeout(800)

        meta = panel.locator('#workScreen .item.ses .t2').inner_text()
        check(
            'the session counts both marks and names BOTH pages',
            '2 marks' in meta and '/demo.html' in meta and meta.strip().startswith('2 marks'),
            meta,
        )
        check(
            'the name did not follow the designer to the second page',
            panel.locator('#workScreen .item.ses .sname').inner_text() == 'Pricing — Test Co',
        )

        # ---- renaming ----------------------------------------------------------------
        panel.evaluate("() => document.querySelector('#workScreen .item.ses .sname').click()")
        panel.wait_for_timeout(300)
        check(
            'clicking the name opens an input',
            panel.locator('#workScreen .item.ses input[data-rename-input]').count() == 1,
        )
        panel.fill('#workScreen .item.ses input[data-rename-input]', 'CTA colour pass')
        panel.press('#workScreen .item.ses input[data-rename-input]', 'Enter')
        panel.wait_for_timeout(600)
        check(
            'the rename sticks',
            panel.locator('#workScreen .item.ses .sname').inner_text() == 'CTA colour pass',
            panel.locator('#workScreen .item.ses .sname').inner_text(),
        )

        # AND ON THE LIST SCREEN, which is where renaming actually happens now that the panel
        # opens there. The Enter/blur handlers were bound to the marking screen only, so
        # pressing Enter on the list did nothing at all — Done did not work on rename.
        panel.evaluate("() => document.getElementById('screenBtn').click()")
        panel.wait_for_timeout(400)
        panel.evaluate("() => document.querySelector('#sessions .item.ses .sname').click()")
        panel.wait_for_timeout(300)
        check(
            'a name on the LIST screen opens an input too',
            panel.locator('#sessions input[data-rename-input]').count() == 1,
        )
        panel.fill('#sessions input[data-rename-input]', 'Renamed from the list')
        panel.press('#sessions input[data-rename-input]', 'Enter')
        panel.wait_for_timeout(600)
        check(
            'and Enter commits it there',
            panel.locator('#sessions .item.ses .sname').first.inner_text()
            == 'Renamed from the list',
            panel.locator('#sessions .item.ses .sname').first.inner_text(),
        )
        panel.evaluate("() => document.getElementById('markBtn').click()")
        panel.wait_for_timeout(400)
        check(
            'and the marking screen shows the same name',
            panel.locator('#workScreen .item.ses .sname').inner_text() == 'Renamed from the list',
            panel.locator('#workScreen .item.ses .sname').inner_text(),
        )

        # ---- Build ---------------------------------------------------------------------
        check(
            'Clear all changes is the footer control before a build',
            panel.locator('#resetBtn').inner_text().startswith('Clear'),
            panel.locator('#resetBtn').inner_text(),
        )
        build_label = panel.locator('#build').inner_text()
        check(
            'Build counts what it is about to send', build_label == 'Build 2 changes', build_label
        )

        panel.evaluate("() => document.getElementById('build').click()")
        # The spinner is the fix for "I click the build and I don't see anything happening".
        # SAMPLED IN A LOOP, not once after a sleep: a single sample is a race against a
        # localhost round trip, and a check that passes four runs in five is worse than no
        # check — it teaches people to re-run until it is green. The loop stops the moment
        # the button settles, so a spinner that never appeared still fails.
        spinning = False
        for _ in range(160):
            if panel.locator('#build .spin').count() == 1 and panel.locator('#build').is_disabled():
                spinning = True
                break
            if panel.locator('#build').inner_text() == 'Sent to build':
                break
            panel.wait_for_timeout(25)
        panel.wait_for_timeout(4000)
        status = panel.locator('#status').inner_text()
        check('Build showed a spinner while the request was in flight', spinning, status)
        check('Build reports Accepted', 'Accepted' in status, f'status={status!r}')
        check(
            'Build is now spent and says so',
            panel.locator('#build').inner_text() == 'Sent to build'
            and panel.locator('#build').is_disabled(),
            panel.locator('#build').inner_text(),
        )
        check(
            'Clear all changes was REPLACED by See the build',
            'See the build' in panel.locator('#resetBtn').inner_text(),
            panel.locator('#resetBtn').inner_text(),
        )

        # ---- the poll ------------------------------------------------------------------
        settled, link, pill = '', '', ''
        # 2 minutes. A real resolve over two pages on a busy machine has taken 70s+, and a
        # window that fits the fast case is a test that fails for a reason that is not the
        # product's.
        for _ in range(80):
            panel.wait_for_timeout(1500)
            pill = pill_of(panel.locator('#workScreen .item.ses .st-pill').first)
            link = (
                panel.locator('#workScreen .item.ses button[data-open]').first.get_attribute(
                    'data-open'
                )
                if panel.locator('#workScreen .item.ses button[data-open]').count()
                else ''
            )
            if pill in ('done', 'failed'):
                settled = pill
                break
        check(
            'the row followed the build to a settled status',
            settled in ('done', 'failed'),
            f'pill={pill!r} after polling',
        )
        check(
            'the row carries a link to the build once the poll answers',
            link != '',
            f'link={link!r}',
        )
        print(f'\n  session row now: {panel.locator(".item.ses").first.inner_text()!r}')
        print(f'  link: {link}')

        # ---- the pull request, when a runner is actually running --------------------------
        # OPT-IN. The arc ends at "tickets queued"; the PR is opened by the runner minutes
        # later, and most runs of this script have no runner. Asserting it unconditionally
        # would fail for a reason that is not the extension's.
        if os.environ.get('VARIC_E2E_EXPECT_PR') == '1':
            pr = ''
            for _ in range(80):
                panel.wait_for_timeout(4000)
                button = panel.locator('#workScreen .item.ses button.pr')
                if button.count():
                    pr = button.first.get_attribute('data-open') or ''
                    break
            check(
                'the row picks up the pull request the runner opened',
                pr.startswith('http'),
                f'pr={pr!r}',
            )
            check(
                'and the footer offers it over the run once it exists',
                'pull request' in panel.locator('#resetBtn').inner_text().lower(),
                panel.locator('#resetBtn').inner_text(),
            )
            print(f'  PR: {pr}')

        # ---- the clause no unit test can reach -----------------------------------------
        site.bring_to_front()
        panel.wait_for_timeout(300)
        to_work(panel)
        arm_pick(panel)
        mark(site, 'cta-book', 'Talk to us instead')
        panel.wait_for_timeout(1200)
        # The MARKING screen shows only the session you are in — the sent one moved to the
        # session screen, which is what the header count is for.
        here = panel.locator('#workScreen .item.ses').count()
        check(
            'a mark made AFTER a build opens a NEW session',
            here == 1,
            f'{here} rows on the marking screen',
        )
        check(
            'and the sent one is still counted, on the session screen',
            'Sessions · 2' in panel.locator('#screenBtn').inner_text(),
            panel.locator('#screenBtn').inner_text(),
        )
        check(
            'the back arrow is on the marking side only',
            panel.locator('#workScreen').is_visible() and panel.locator('#screenBtn').is_visible(),
        )
        check(
            'Build is pressable again, for the new session',
            not panel.locator('#build').is_disabled()
            and panel.locator('#build').inner_text() == 'Build 1 change',
            panel.locator('#build').inner_text(),
        )
        check(
            'the new session is a draft with its own name',
            pill_of(panel.locator('#workScreen .item.ses .st-pill').first) == 'draft'
            and panel.locator('#workScreen .item.ses .sname').first.inner_text()
            == 'Demo — Test Co',
            panel.locator('#workScreen .item.ses .sname').first.inner_text(),
        )

        # ---- the list screen -----------------------------------------------------------
        check(
            'the way back is a labelled arrow carrying the count',
            panel.locator('#screenBtn').is_visible()
            and '‹ Sessions · 2' in panel.locator('#screenBtn').inner_text(),
            panel.locator('#screenBtn').inner_text(),
        )
        panel.evaluate("() => document.getElementById('screenBtn').click()")
        panel.wait_for_timeout(400)
        check(
            'it opens a screen that is ONLY the sessions',
            panel.locator('#listScreen').is_visible()
            and not panel.locator('#workScreen').is_visible()
            and panel.locator('#sessions .item.ses').count() == 2,
            f'{panel.locator("#sessions .item.ses").count()} rows',
        )
        panel.evaluate("() => document.getElementById('markBtn').click()")
        panel.wait_for_timeout(400)
        check(
            'Mark up this page returns to the marking surface',
            panel.locator('#workScreen').is_visible(),
        )

        panel.screenshot(
            path=os.environ.get('VARIC_E2E_SHOT', '/tmp/varic-sessions-panel.png'), full_page=True
        )
        print(json.dumps({'settled': settled, 'link': link}, indent=2))
    finally:
        ctx.close()

print(f'\n  {len(ok)} passed, {len(fail)} failed')
if fail:
    print('  failed: ' + ', '.join(fail))
    sys.exit(1)
