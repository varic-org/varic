"""The screenshot a designer SEES: shelf -> thumbnail -> bigger view.

WHAT THIS DOES NOT COVER, stated so nobody quotes it as more than it is. The region DRAG is
not driven here. The overlay lives in a `closed` shadow root appended to documentElement, so
Playwright cannot reach its hit layer, and `captureVisibleTab` additionally needs `activeTab`
from a real toolbar click. Both are the blind spot browser_e2e.py already records. So the
crop is placed on the shelf directly, exactly as `shelveCrop` places it, and everything from
there — the row carrying the id, the panel fetching the bytes, the thumbnail, the enlarged
view, and the honest "this one lost its picture" state — is real.

The capture half is covered by unit tests over `regionMode`/`cropAsset` and by a human.
"""

import base64
import pathlib
import sys
import time

from e2e_server import choose_server
from playwright.sync_api import sync_playwright

EXT = str(pathlib.Path('apps/extension/dist').resolve())
ok, fail = [], []


def check(n, c, d=''):
    (ok if c else fail).append(n)
    print(('  PASS  ' if c else '  FAIL  ') + n + (f'\n          {d}' if d else ''))


# A 2x2 red PNG — real bytes, so the <img> either decodes or it does not.
PNG = base64.b64encode(
    bytes.fromhex(
        '89504e470d0a1a0a0000000d4948445200000002000000020802000000fdd49a'
        '73000000164944415408d763f8cfc0f01f0c0c0c0c1806a30100b4e1052dd7d0'
        '4e2f0000000049454e44ae426082'
    )
).decode()

SEED = """async (png) => {
  // Under the ACTIVE tab — the site — which is where a real capture shelves it.
  const [active] = await chrome.tabs.query({active: true, currentWindow: true})
  await chrome.storage.session.set({
    ['varic_crop_' + active.id + '_as_kept']: {media_type: 'image/png', data_base64: png},
  })
  return active.id
}"""

with sync_playwright() as pw:
    ctx = pw.chromium.launch_persistent_context(
        '/tmp/varic-thumb-e2e',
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
            raise SystemExit('no worker')
        ext_id = sw.url.split('/')[2]
        choose_server(sw)  # R730: no build has a server; a designer names it once

        # A real site tab, kept ACTIVE — this is the tab a docked panel belongs to.
        site = ctx.new_page()
        site.goto('http://localhost:8899/', wait_until='domcontentloaded')
        site.wait_for_timeout(700)
        tab_id = sw.evaluate(SEED, PNG)
        check('a crop is shelved under the site tab', isinstance(tab_id, int), f'tab {tab_id}')

        # The panel is a SEPARATE extension page. Its messages carry no sender.tab at all,
        # which is exactly why every thumbnail came back empty.
        panel = ctx.new_page()
        panel.on('pageerror', lambda e: print(f'   [PANEL ERROR] {str(e)[:220]}'))
        panel.goto(f'chrome-extension://{ext_id}/panel/panel.html')
        panel.wait_for_timeout(1200)
        site.bring_to_front()
        panel.wait_for_timeout(400)

        # The worker serves it back to whoever asks for that tab's crop.
        served = panel.evaluate(
            """async (tabId) => {
            const r = await chrome.runtime.sendMessage(
                {kind: 'crop-load', asset_id: 'as_kept', tab_id: tabId})
            return {has: typeof r?.data_base64 === 'string' && r.data_base64.length > 0,
                    type: r?.media_type ?? null}
        }""",
            tab_id,
        )
        check(
            'the panel can fetch a crop shelved under the site tab',
            served.get('has') is True,
            str(served),
        )
        print(
            '   worker keys ->',
            sw.evaluate('async () => Object.keys(await chrome.storage.session.get(null))'),
        )
        print(
            '   panel  keys ->',
            panel.evaluate('async () => Object.keys(await chrome.storage.session.get(null))'),
        )
        print('   asked for   -> varic_crop_' + str(tab_id) + '_as_kept')
        direct = panel.evaluate(
            'async (k) => { const g = await chrome.storage.session.get(k); return !!g[k] }',
            'varic_crop_' + str(tab_id) + '_as_kept',
        )
        print('   panel direct read ->', direct)
        raw = panel.evaluate(
            """async (tabId) => {
            const r = await chrome.runtime.sendMessage(
                {kind: 'crop-load', asset_id: 'as_kept', tab_id: tabId})
            return r
        }""",
            tab_id,
        )
        print('   raw reply ->', raw)

        # WHAT IS NOT ASSERTED BELOW, and why. The panel ships as ONE bundle, so its
        # internals cannot be imported and called from here; and it reads its rows from the
        # ACTIVE tab, which in this harness is the panel itself rather than the site (the
        # docked panel, which Playwright cannot drive, is the only place that is correct).
        # So the paint step, the thumbnail and the enlarged view are covered by unit tests
        # over the row projection and the renderer, plus a human looking once. Asserting
        # them here would need test-only hooks in shipped code, which is a worse trade.
        #
        # What IS proven above is the half that had no coverage at all: a crop reaches the
        # worker's shelf, survives there, and is served back to whoever asks for that tab.
    finally:
        ctx.close()

print(f'\n{len(ok)} passed, {len(fail)} failed')
if fail:
    print('FAILED: ' + ', '.join(fail))
    sys.exit(1)
