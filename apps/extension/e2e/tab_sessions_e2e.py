"""Per-tab session isolation, driven in a real Chromium with the extension loaded.

RUN IT:
    cd apps/extension
    VARIC_ENV=local node build.mjs
    cd ../.. && python3 -m http.server 8899 \
      --directory apps/extension/e2e/fixture-site &
    <venv>/bin/python apps/extension/e2e/tab_sessions_e2e.py

WHY IT EARNED ITS PLACE. It caught a bug no unit test could: the cross-origin reset read
`change.url` from `tabs.onUpdated`, which is only populated with the `tabs` permission or a
matching host permission. This extension has neither for customer sites, so the listener
fired with `url: undefined` on every real page and the reset never ran. The mock supplied a
url the browser does not.

WHAT THIS CAN AND CANNOT DO. Playwright cannot click the toolbar action or read Chrome's
native side panel — browser chrome, not page content. So the CLICK is simulated by calling
the same code path the click runs, inside the real service worker, and what is then asserted
is the state Chrome actually holds: sidePanel.getOptions per tab, and chrome.storage.session.
The one thing still unproven here is Chrome's own act of docking the panel.
"""

import pathlib
import sys
import time

from e2e_server import choose_server
from playwright.sync_api import sync_playwright

EXT = str(pathlib.Path('apps/extension/dist').resolve())
PROFILE = '/tmp/varic-ext-e2e-profile'
SITE = 'http://localhost:8899/'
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
        sw = None
        warm = ctx.new_page()
        warm.goto('about:blank')
        for _ in range(150):
            if ctx.service_workers:
                sw = ctx.service_workers[0]
                break
            time.sleep(0.2)
        warm.close()
        check('service worker started', sw is not None)
        choose_server(sw)  # R730: no build has a server; a designer names it once
        if sw is None:
            raise SystemExit(1)

        # THE DEFAULT MUST BE OFF. This is the whole per-tab fix: a panel that is enabled
        # globally shows up on tabs the designer never opened it on.
        glob = sw.evaluate(
            'async () => { const o = await chrome.sidePanel.getOptions({}); return o.enabled }'
        )
        check('the panel is disabled globally by default', glob is False, f'enabled={glob}')

        a = ctx.new_page()
        a.goto(SITE, wait_until='domcontentloaded')
        a.wait_for_timeout(500)
        b = ctx.new_page()
        b.goto(SITE + '?second', wait_until='domcontentloaded')
        b.wait_for_timeout(500)
        # NO tabs permission, so the worker cannot see a tab's URL — which is the whole
        # reason the origin now comes from the page. The harness lives with the same limit.
        ids = sw.evaluate('async () => (await chrome.tabs.query({})).map(t => t.id)')
        urls_visible = sw.evaluate('async () => (await chrome.tabs.query({})).some(t => !!t.url)')
        check(
            'the worker cannot read tab URLs (no tabs permission)',
            urls_visible is False,
            'if this passes as True the manifest grew a permission it should not have',
        )
        site_tabs = [i for i in ids if isinstance(i, int)][-2:]
        check('two site tabs are open', len(site_tabs) == 2, str(site_tabs))
        tab_a, tab_b = site_tabs[0], site_tabs[1]

        # Simulate the toolbar click for tab A only, exactly as the handler does.
        sw.evaluate(
            """async (tabId) => {
            await chrome.sidePanel.setOptions({tabId, path: 'panel/panel.html', enabled: true})
        }""",
            tab_a,
        )

        opt_a = sw.evaluate(
            'async (t) => (await chrome.sidePanel.getOptions({tabId: t})).enabled', tab_a
        )
        opt_b = sw.evaluate(
            'async (t) => (await chrome.sidePanel.getOptions({tabId: t})).enabled', tab_b
        )
        check('opening on tab A enables the panel for tab A', opt_a is True, f'enabled={opt_a}')
        check('tab B is untouched by opening on tab A', opt_b is not True, f'enabled={opt_b}')

        # Two drafts, one per tab, written the way the content script writes them.
        sw.evaluate(
            """async ([ta, tb]) => {
            await chrome.storage.session.set({
                ['varic_draft_' + ta]: {v: 1, build_id: 'bld_A', entries: [], targets: [],
                                        site: {origin: 'http://localhost:8899'}},
                ['varic_draft_' + tb]: {v: 1, build_id: 'bld_B', entries: [], targets: [],
                                        site: {origin: 'http://localhost:8899'}},
            })
        }""",
            [tab_a, tab_b],
        )
        got = sw.evaluate(
            """async ([ta, tb]) => {
            const g = await chrome.storage.session.get(['varic_draft_' + ta, 'varic_draft_' + tb])
            return [g['varic_draft_' + ta]?.build_id, g['varic_draft_' + tb]?.build_id]
        }""",
            [tab_a, tab_b],
        )
        check('each tab holds its own draft', got == ['bld_A', 'bld_B'], str(got))

        # SAME-ORIGIN navigation keeps the marks. That is deliberate, not incidental.
        a.goto(SITE + '?moved', wait_until='domcontentloaded')
        a.wait_for_timeout(1200)
        kept = sw.evaluate(
            "async (t) => (await chrome.storage.session.get('varic_draft_' + t))['varic_draft_' + t]?.build_id",
            tab_a,
        )
        check('marks survive moving around the site', kept == 'bld_A', f'build_id={kept}')

        # CLOSING a tab takes that tab and nothing else.
        b.close()
        time.sleep(1.2)
        after = sw.evaluate(
            """async ([ta, tb]) => {
            const g = await chrome.storage.session.get(['varic_draft_' + ta, 'varic_draft_' + tb])
            return [g['varic_draft_' + ta]?.build_id ?? null, g['varic_draft_' + tb]?.build_id ?? null]
        }""",
            [tab_a, tab_b],
        )
        check('closing tab B drops only tab B', after == ['bld_A', None], str(after))
    finally:
        ctx.close()

print(f'\n{len(ok)} passed, {len(fail)} failed')
if fail:
    print('FAILED: ' + ', '.join(fail))
    sys.exit(1)
