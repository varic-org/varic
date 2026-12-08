"""A sent LOCAL-plane session, seeded into the panel's own store and then OPENED from the
list — in a real Chromium.

WHY THIS EXISTS. Round 2 of docs/private/EXTENSION_HANDOFF_PLAN.md (R246) has two halves the unit
suite cannot reach. `linkFor`, `footerFor` and the controller's `view()` are pinned in
vitest, but the press that joins them lives in panel.ts — which touches `document` at module
scope and so is loaded by no test — and whether a real Chrome lets a press on a row's BODY
fall through `sessions.click` to `view()` and the marking screen, with the ledger open, the
footer saying `See the build ↗` and the Build button spent, is a browser question. So is the
other half: that a LOCAL row draws a ↗ at all (round 1 hid it) and that the caption it
replaced is gone from the rendered panel, not merely from a string table.

WHY THE SESSION IS SEEDED, NOT BUILT. sessions_e2e.py drives a real Build and follows the
poll — which needs an origin the account can build to AND a project on the LOCAL plane so
the poll answers `local: true`; the e2e account has neither. The list is
`chrome.storage.session['varic_sessions_<tabId>']` (tabSessionStore.ts), keyed by the tab
that was ACTIVE when the panel refreshed (tabAction.ts), holding what `sync()` and
`applyStatus` write and `reviveSessions` reads back. The seed is that shape, field for field,
written through the worker; `id` IS the draft's `build_id`. `sent_at` sits twenty minutes back
so `isSettled` holds and the 5s poll never asks the API about a build that does not exist. A
CLOUD row rides along so the two link keys — `twin` for local, `project_id` for cloud — are
proven side by side in one rendered list.

NO TAB IS OPENED. The row's ↗ and the footer both call `chrome.tabs.create` from the panel
document; that one function is replaced with a recorder before the presses, so the URL each
press would open is READ and nothing opens. Should the swap ever be refused, the fallback
catches the page Chrome opens, reads its URL and closes it.

THE SITE TAB STAYS ACTIVE. Every panel refresh keys the list on the active tab, so a press
that activated the panel tab would reload an empty list under the test; the panel is driven
as a background tab (the harness's standing idiom — browser_e2e.py on why the docked panel
cannot be driven) and the active tab is re-read after the first press to prove it stayed put.

RUN IT with the fixture site on 8899 and a build pointed at the stack under test:
    VARIC_ENV=local npm run build --prefix apps/extension
    <venv>/bin/python apps/extension/e2e/session_open_e2e.py
VARIC_E2E_APP is the app base the links must carry (default http://localhost:5175) — it is
also the server the run chooses for the extension.
"""

import datetime
import os
import pathlib
import shutil
import sys
import time

from e2e_server import choose_server
from playwright.sync_api import sync_playwright

EXT = str(pathlib.Path('apps/extension/dist').resolve())
PROFILE = '/tmp/varic-session-open-e2e'
SITE = 'http://localhost:8899/'
APP = os.environ.get('VARIC_E2E_APP', 'http://localhost:5175')
LOCAL_ID = 'bld_local_seed'
CLOUD_ID = 'bld_cloud_seed'
LOCAL_LINK = f'{APP}/open?twin=33&tab=workflows&run=42'
CLOUD_LINK = f'{APP}/open?project_id=7&tab=workflows&run=9'
NAME = 'Pricing — Test Co'
MARK_LABEL = 'Make the Team CTA green'
OLD_CAPTION = 'Watch it in the desktop app'

ok, fail = [], []
errors: list[str] = []


def check(name, cond, detail=''):
    (ok if cond else fail).append(name)
    print(('  PASS  ' if cond else '  FAIL  ') + name + (f'\n          {detail}' if detail else ''))


def minutes_ago(minutes):
    at = datetime.datetime.now(datetime.UTC) - datetime.timedelta(minutes=minutes)
    return at.isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def seeded_rows():
    """Two sent rows, the way the poll leaves them. `local: true` is the whole difference."""
    mark = {
        'key': 'e1',
        'mode': 'pick',
        'label': MARK_LABEL,
        'outcome': 'placed',
        'reason': '',
        'commit': 'abc1234def5678',
    }
    local = {
        'id': LOCAL_ID,
        'name': NAME,
        'named': False,
        'created_at': minutes_ago(25),
        'sent_at': minutes_ago(20),
        'marks': 1,
        'pages': ['/'],
        'status': 'done',
        'failure_reason': '',
        'project_id': 33,
        'run_id': 42,
        'changed': 1,
        'ledger': [mark],
        'local': True,
    }
    cloud = {
        **local,
        'id': CLOUD_ID,
        'name': 'Demo — Test Co',
        'created_at': minutes_ago(45),
        'sent_at': minutes_ago(40),
        'pages': ['/demo.html'],
        'project_id': 7,
        'run_id': 9,
    }
    del cloud['local']
    return [local, cloud]


def text(loc):
    return loc.first.inner_text() if loc.count() else ''


def attr(loc, name):
    return loc.first.get_attribute(name) if loc.count() else None


shutil.rmtree(PROFILE, ignore_errors=True)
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
    # The fallback recorder: any page Chrome opens on its own while the panel is driven.
    caught = []
    ctx.on('page', lambda pg: caught.append(pg))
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
        choose_server(sw, APP)  # R730: no build has a server; a designer names it once

        # Signed in the way the worker reads it (authStatus is the stored token, nothing
        # else; only an explicit sign-out clears it). Not the thing under test — the list
        # renders signed out too — but the reported state was signed in, and the header
        # should look like it.
        sw.evaluate(
            """async () => {
                const keys = await chrome.storage.session.get(null)
                const stale = Object.keys(keys).filter(k => k.startsWith('varic_sessions_')
                    || k.startsWith('varic_draft_'))
                if (stale.length) await chrome.storage.session.remove(stale)
                await chrome.storage.session.set(
                    {varic_extension_token: 'e2_seeded_not_a_real_token', varic_account: 'd@x.com'})
            }"""
        )

        site = ctx.new_page()
        site.goto(SITE, wait_until='domcontentloaded')
        site.wait_for_timeout(700)
        panel = ctx.new_page()
        panel.on('pageerror', lambda e: errors.append(str(e)[:300]))
        panel.on('console', lambda m: errors.append(m.text[:300]) if m.type == 'error' else None)
        panel.goto(f'chrome-extension://{ext_id}/panel/panel.html')
        panel.wait_for_timeout(1200)
        caught.clear()

        # ---- THE TAB THE PANEL KEYS ON -------------------------------------------------
        # Asked the way tabAction.ts asks — from the panel document, with the site in front —
        # so the seed goes under the exact key the panel will read.
        site.bring_to_front()
        panel.wait_for_timeout(300)
        tab_id = panel.evaluate(
            'async () => (await chrome.tabs.query({active: true, currentWindow: true}))[0]?.id ?? null'
        )
        check(
            'the panel resolves the site tab as the one it drives',
            isinstance(tab_id, int),
            str(tab_id),
        )
        key = f'varic_sessions_{tab_id}'
        sw.evaluate(
            'async ([k, rows]) => chrome.storage.session.set({[k]: rows})', [key, seeded_rows()]
        )
        stored = sw.evaluate(
            'async (k) => ((await chrome.storage.session.get(k))[k] ?? []).map(r => r.id)', key
        )
        check(
            "the seed landed in the panel's own store", stored == [LOCAL_ID, CLOUD_ID], str(stored)
        )

        site.bring_to_front()
        panel.reload()
        panel.wait_for_timeout(1500)
        # The nudge a docked panel would get from the page (site_state_e2e.settle).
        sw.evaluate(
            "async () => { try { await chrome.runtime.sendMessage({kind:'draft-changed'}) } catch (e) {} }"
        )
        panel.wait_for_timeout(1200)

        # ---- 1. THE LIST -----------------------------------------------------------------
        check(
            'the panel opens on the sessions list',
            panel.locator('#listScreen').is_visible()
            and not panel.locator('#workScreen').is_visible(),
        )
        row = panel.locator(f'#sessions .item.ses[data-session="{LOCAL_ID}"]')
        check(
            'the seeded LOCAL session is on the list under its name',
            row.count() == 1 and text(row.locator('.sname')) == NAME,
            f'rows={panel.locator("#sessions .item.ses").count()} '
            f'name={text(row.locator(".sname"))!r}',
        )
        print(f'   list row: {text(row)!r}')
        link = attr(row.locator('button.seebuild:not(.pr)'), 'data-open')
        check(
            'a LOCAL row draws its ↗, keyed by the cloud twin',
            link == LOCAL_LINK,
            f'data-open={link!r}',
        )
        cloud = panel.locator(f'#sessions .item.ses[data-session="{CLOUD_ID}"]')
        cloud_link = attr(cloud.locator('button.seebuild:not(.pr)'), 'data-open')
        check(
            'and a CLOUD row beside it still keys project_id',
            cloud_link == CLOUD_LINK,
            f'data-open={cloud_link!r}',
        )
        body = panel.inner_text('body')
        check(
            f'"{OLD_CAPTION}" is gone from the rendered panel', OLD_CAPTION not in body, body[:300]
        )
        check(
            'the ledger is closed on the list until asked',
            attr(row.locator('button[data-ledger]'), 'aria-expanded') == 'false'
            and attr(row.locator('ul.marks'), 'hidden') is not None,
            f'aria-expanded={attr(row.locator("button[data-ledger]"), "aria-expanded")!r}',
        )

        # ---- 2. THE ROW'S REAL CONTROLS STILL WIN ------------------------------------------
        stubbed = panel.evaluate(
            """() => {
                window.__opened = []
                try {
                    chrome.tabs.create = (o) => {
                        window.__opened.push(o && o.url)
                        return Promise.resolve({id: -1})
                    }
                } catch (e) {}
                return chrome.tabs.create.toString().includes('__opened')
            }"""
        )
        print(
            '   chrome.tabs.create '
            + (
                'replaced with a recorder'
                if stubbed
                else 'NOT replaceable — catching the tab instead'
            )
        )

        def opened():
            """Every URL a press asked Chrome to open, from the recorder or the caught tabs."""
            urls = list(
                panel.evaluate(
                    '() => { const u = window.__opened ?? []; window.__opened = []; return u }'
                )
            )
            for pg in list(caught):
                try:
                    pg.wait_for_load_state('domcontentloaded', timeout=3000)
                except Exception:
                    pass
                urls.append(pg.url)
                pg.close()
                caught.remove(pg)
            return urls

        def press(selector, settle=500):
            panel.locator(selector).first.click()
            panel.wait_for_timeout(settle)

        ledger_btn = f'#sessions .item.ses[data-session="{LOCAL_ID}"] button[data-ledger]'
        press(ledger_btn)
        active = sw.evaluate(
            'async () => (await chrome.tabs.query({active: true, lastFocusedWindow: true}))[0]?.id ?? null'
        )
        check(
            'a press on the panel tab leaves the site tab active (harness precondition)',
            active == tab_id,
            f'active tab={active} site tab={tab_id} — a moved tab keys the list on the wrong id',
        )
        check(
            'the disclosure line toggles the ledger IN PLACE on the list — no screen change',
            panel.locator('#listScreen').is_visible()
            and attr(row.locator('button[data-ledger]'), 'aria-expanded') == 'true'
            and row.locator('ul.marks').is_visible()
            and MARK_LABEL in text(row.locator('ul.marks')),
            f'listScreen visible={panel.locator("#listScreen").is_visible()} '
            f'marks={text(row.locator("ul.marks"))[:120]!r}',
        )
        press(ledger_btn)
        check(
            'and closes it again',
            attr(row.locator('button[data-ledger]'), 'aria-expanded') == 'false'
            and panel.locator('#listScreen').is_visible(),
        )
        press(f'#sessions .item.ses[data-session="{LOCAL_ID}"] button[data-rename]', 300)
        check(
            'the name opens a rename input, still on the list',
            panel.locator('#sessions input[data-rename-input]').count() == 1
            and panel.locator('#listScreen').is_visible(),
        )
        panel.locator('#sessions input[data-rename-input]').press('Escape')
        panel.wait_for_timeout(400)
        check(
            'Escape keeps the old name',
            text(row.locator('.sname')) == NAME,
            text(row.locator('.sname')),
        )
        before_pages = len(ctx.pages)
        press(f'#sessions .item.ses[data-session="{LOCAL_ID}"] button.seebuild:not(.pr)')
        went = opened()
        check(
            'the ↗ on the list asks Chrome for the twin link and changes no screen',
            went == [LOCAL_LINK] and panel.locator('#listScreen').is_visible(),
            f'opened={went}',
        )
        check(
            'and no tab was actually opened by the harness press',
            not stubbed or len(ctx.pages) == before_pages,
            f'pages {before_pages} -> {len(ctx.pages)}',
        )

        # ---- 3. THE ROW BODY OPENS THE SESSION ---------------------------------------------
        press(f'#sessions .item.ses[data-session="{LOCAL_ID}"] .t2', 700)
        work_row = panel.locator(f'#listwrap .item.ses[data-session="{LOCAL_ID}"]')
        listwrap = text(panel.locator('#listwrap'))
        check(
            'pressing the row body lands on the marking screen',
            panel.locator('#workScreen').is_visible()
            and not panel.locator('#listScreen').is_visible(),
            f'workScreen visible={panel.locator("#workScreen").is_visible()}',
        )
        check(
            'showing THAT session under "This session"',
            # `.secl` is uppercased by the stylesheet and innerText reads it that way (the
            # same trap sessions_e2e.pill_of documents), so the label is compared case-blind.
            'this session' in listwrap.lower()
            and work_row.count() == 1
            and text(work_row.locator('.sname')) == NAME,
            f'listwrap={listwrap[:200]!r}',
        )
        check(
            'with its ledger OPEN — the mark and its verdict are the first thing seen',
            attr(work_row.locator('button[data-ledger]'), 'aria-expanded') == 'true'
            and work_row.locator('ul.marks').is_visible()
            and MARK_LABEL in text(work_row.locator('ul.marks')),
            f'aria-expanded={attr(work_row.locator("button[data-ledger]"), "aria-expanded")!r} '
            f'marks={text(work_row.locator("ul.marks"))[:120]!r}',
        )
        check(
            "and no change list under it — the tab's live draft is not what that build was made of",
            panel.locator('#listwrap .item:not(.ses)').count() == 0
            and 'Nothing picked yet' not in listwrap,
            listwrap[:200],
        )
        status = text(panel.locator('#status'))
        print(f'   status line: {status!r}')
        check('the status line is on screen', status.strip() != '', repr(status))
        check(
            'Build reads spent, as it did right after pressing Build',
            text(panel.locator('#build')) == 'Sent to build'
            and panel.locator('#build').is_disabled(),
            text(panel.locator('#build')),
        )
        footer = panel.locator('#resetBtn')
        check(
            'the footer offers See the build ↗, enabled, pointing at the twin link',
            text(footer) == 'See the build ↗'
            and not footer.is_disabled()
            and attr(footer, 'title') == LOCAL_LINK,
            f'text={text(footer)!r} disabled={footer.is_disabled()} title={attr(footer, "title")!r}',
        )
        check(
            'the row keeps its ↗ on the marking screen',
            attr(work_row.locator('button.seebuild:not(.pr)'), 'data-open') == LOCAL_LINK,
        )
        check('the back arrow is on screen', panel.locator('#screenBtn').is_visible())

        # ---- 4. THE FOOTER AND THE ROW ↗ BOTH ASK FOR THE SAME LINK -----------------------
        press('#resetBtn')
        went = opened()
        check(
            'pressing See the build ↗ asks Chrome for the twin link',
            went == [LOCAL_LINK],
            f'opened={went}',
        )
        press(f'#listwrap .item.ses[data-session="{LOCAL_ID}"] button.seebuild:not(.pr)')
        went = opened()
        check(
            "the marking screen's row ↗ asks for the same link",
            went == [LOCAL_LINK],
            f'opened={went}',
        )
        check(
            'viewing survived the presses — still on the marking screen with that session',
            panel.locator('#workScreen').is_visible() and work_row.count() == 1,
        )

        # ---- 5. MARK UP THIS PAGE ENDS VIEWING ---------------------------------------------
        press('#screenBtn')
        check('the back arrow returns to the list', panel.locator('#listScreen').is_visible())
        press('#markBtn', 800)
        listwrap = text(panel.locator('#listwrap'))
        check(
            'Mark up this page lands on the marking screen with the LIVE draft',
            panel.locator('#workScreen').is_visible() and 'Nothing picked yet' in listwrap,
            listwrap[:200],
        )
        check(
            'the viewed session is gone from the marking screen',
            panel.locator('#listwrap .item.ses').count() == 0,
            f'{panel.locator("#listwrap .item.ses").count()} session rows',
        )
        check(
            'and the footer is the clear again, not See the build',
            text(footer) == 'Clear all changes',
            text(footer),
        )
        check(
            'Build is a fresh Build, not spent',
            text(panel.locator('#build')).startswith('Build'),
            text(panel.locator('#build')),
        )
        check('no page errors in the panel during the run', errors == [], '; '.join(errors)[:300])
    finally:
        ctx.close()

print(f'\n{len(ok)} passed, {len(fail)} failed')
if fail:
    print('FAILED: ' + ', '.join(fail))
    sys.exit(1)
