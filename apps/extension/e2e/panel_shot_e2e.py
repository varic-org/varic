"""The panel's OWN render path: a shelved crop becomes a visible thumbnail, and enlarges.

WHY THIS EXISTS. Three separate bugs lived in this seam and none was reachable from a unit
test or from the shelf-level e2e: the panel asking the worker for a crop with no way to name
the tab, the overlay appearing unasked, and a cached thumbnail left blank because the list
was redrawn while the fill was in flight. All three were only visible by looking at the
panel, so this drives the panel.

The SITE tab is kept active throughout — a docked panel belongs to the active tab, and that
is what `panelTabId()` resolves. The panel is a tab here only because Playwright cannot drive
Chrome's docked one.
"""

import base64
import pathlib
import sys
import time

from e2e_server import choose_server
from playwright.sync_api import sync_playwright

EXT = str(pathlib.Path('apps/extension/dist').resolve())
SITE = 'http://localhost:8899/'
ok, fail = [], []


def check(n, c, d=''):
    (ok if c else fail).append(n)
    print(('  PASS  ' if c else '  FAIL  ') + n + (f'\n          {d}' if d else ''))


PNG = base64.b64encode(
    bytes.fromhex(
        '89504e470d0a1a0a0000000d4948445200000002000000020802000000fdd49a'
        '73000000164944415408d763f8cfc0f01f0c0c0c0c1806a30100b4e1052dd7d0'
        '4e2f0000000049454e44ae426082'
    )
).decode()

# A draft holding ONE region mark whose crop is available — the shape the content script
# hydrates and `toRows` projects into a row carrying `assetId`.
SEED = """async ([png, origin]) => {
  const [tab] = await chrome.tabs.query({active: true, currentWindow: true})
  const draft = {
    v: 1, build_id: 'bld_seen', idempotency_key: 'bld_seen',
    created_at: new Date(0).toISOString(),
    site: {origin, branch: 'main', branch_source: 'default'},
    page: {url: origin + '/', path: '/'}, environment: {},
    capabilities: ['crops', 'region'], build_hints: [],
    assets: [{asset_id: 'as_seen', role: 'crop', media_type: 'image/png', w: 2, h: 2,
              bytes: 70, sha256: 'x', upload: 'presigned'}],
    targets: [], fingerprints: [],
    entries: [{
      entry_id: 'e_seen', mode: 'region', created_at: new Date(0).toISOString(),
      note: 'tighten this', targets: [],
      intent: {kind: 'area', disposition: 'change', marks: [], bounds: {rect: {x:1,y:2,w:296,h:244}},
               declarations: [{property: 'padding', from: '16px', to: '24px'},
                              {property: 'margin', from: '0px', to: '12px'}],
               image: {available: true, asset_id: 'as_seen', media_type: 'image/png', w: 2, h: 2, bytes: 70}},
    }],
  }
  await chrome.storage.session.set({
    ['varic_draft_' + tab.id]: draft,
    ['varic_crop_' + tab.id + '_as_seen']: {media_type: 'image/png', data_base64: png},
  })
  return tab.id
}"""

with sync_playwright() as pw:
    ctx = pw.chromium.launch_persistent_context(
        '/tmp/varic-panel-shot',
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

        site = ctx.new_page()
        site.goto(SITE, wait_until='domcontentloaded')
        site.wait_for_timeout(800)
        tab_id = sw.evaluate(SEED, [PNG, 'http://localhost:8899'])
        check(
            'a draft and its crop are shelved for the site tab',
            isinstance(tab_id, int),
            str(tab_id),
        )

        # Reload so the content script hydrates the seeded draft.
        site.reload(wait_until='domcontentloaded')
        site.wait_for_timeout(1600)
        rows = sw.evaluate(
            "async (id) => { try { return await chrome.tabs.sendMessage(id, {kind:'draft-list'}) } catch (e) { return {err: String(e)} } }",
            tab_id,
        )
        got = rows.get('rows', []) if isinstance(rows, dict) else []
        check('the content script hydrated the mark', len(got) == 1, str(rows)[:180])
        check(
            'and the row carries the crop id',
            bool(got) and got[0].get('assetId') == 'as_seen',
            str(got)[:180],
        )

        panel = ctx.new_page()
        panel.on('pageerror', lambda e: print(f'   [PANEL ERROR] {str(e)[:220]}'))
        panel.goto(f'chrome-extension://{ext_id}/panel/panel.html')
        panel.wait_for_timeout(1000)
        # SITE ACTIVE. A docked panel belongs to the active tab, and that is what the panel
        # resolves when it asks the worker for a crop.
        # SITE ACTIVE FIRST, then nudge the panel to re-read. Opening the panel as a tab
        # made IT the active tab, so its first refresh asked a tab with no content script.
        # A docked panel never changes which tab is active, so this nudge stands in for the
        # broadcast the page sends whenever the draft moves.
        site.bring_to_front()
        panel.wait_for_timeout(600)
        sw.evaluate(
            "async () => { try { await chrome.runtime.sendMessage({kind: 'draft-changed'}) } catch (e) {} }"
        )
        panel.wait_for_timeout(2800)

        state = panel.evaluate("""() => {
            const b = document.querySelector('button.shot')
            return {
                buttons: document.querySelectorAll('button.shot').length,
                src: b ? ((b.querySelector('img') || {}).src || '').slice(0, 22) : null,
                lost: b ? b.classList.contains('lost') : null,
                expanded: !!document.querySelector('.shotPanel:not([hidden])'),
            }
        }""")
        check('the list drew a screenshot button', state.get('buttons') == 1, str(state))
        check(
            'the thumbnail has real pixels',
            (state.get('src') or '').startswith('data:image'),
            str(state),
        )
        check('nothing is expanded until asked', state.get('expanded') is False, str(state))

        panel.click('.item')
        panel.wait_for_timeout(700)
        opened = panel.evaluate("""() => {
            const p = document.querySelector('.shotPanel:not([hidden])')
            const i = p && p.querySelector('img')
            const row = p && p.closest('.item')
            return {open: !!p, decoded: !!(i && i.naturalWidth > 0),
                    // The accordion must live INSIDE the row it belongs to — that is the
                    // whole reason it is not a modal.
                    insideRow: !!row,
                    // And the row's own words must still be readable beside it.
                    wordsVisible: !!(row && row.querySelector('.bd') &&
                        row.querySelector('.bd').getBoundingClientRect().height > 0)}
        }""")
        check('clicking expands the accordion', opened.get('open') is True, str(opened))
        decls = panel.evaluate(
            "() => [...document.querySelectorAll('.shotPanel:not([hidden]) .decls li')]"
            '.map(li => li.textContent)'
        )
        # EVERY property, not just the first. A mark that changed padding and margin used
        # to show only one of them anywhere before the pull request.
        check('the drawer lists every declaration', len(decls) == 2, str(decls))
        check('the image decoded', opened.get('decoded') is True, str(opened))
        check(
            'it is inside the row, not over the panel', opened.get('insideRow') is True, str(opened)
        )
        check(
            'the row text it is compared against is still visible',
            opened.get('wordsVisible') is True,
            str(opened),
        )

        # A REDRAW MUST NOT COLLAPSE IT. This is what made the first click look dead:
        # clicking the panel focuses it, focus redraws the list, and the redraw destroyed
        # the accordion the same gesture had just opened.
        sw.evaluate(
            "async () => { try { await chrome.runtime.sendMessage({kind: 'draft-changed'}) } catch (e) {} }"
        )
        panel.wait_for_timeout(1400)
        check(
            'a redraw does not collapse it',
            panel.evaluate("() => !!document.querySelector('.shotPanel:not([hidden])')") is True,
            'the accordion vanished when the list was redrawn',
        )
        check(
            'and the picture is still in it after the redraw',
            panel.evaluate(
                "() => { const i = document.querySelector('.shotPanel:not([hidden]) img');"
                ' return !!(i && i.naturalWidth > 0) }'
            )
            is True,
        )

        # A second click closes it — the same control both ways, which is what an accordion is.
        panel.click('.item')
        panel.wait_for_timeout(500)
        check(
            'clicking again collapses it',
            panel.evaluate("() => document.querySelector('.shotPanel:not([hidden])') === null")
            is True,
        )

        # And nothing was left covering the panel.
        check(
            'no modal overlay is ever created',
            panel.evaluate("() => document.getElementById('shotOverlay') === null") is True,
        )

        # The thumbnail stays inside its square rather than spilling across the row.
        fits = panel.evaluate("""() => {
            const b = document.querySelector('button.shot')
            const i = b.querySelector('img')
            const bb = b.getBoundingClientRect(), ib = i.getBoundingClientRect()
            return {btn: Math.round(bb.width) + 'x' + Math.round(bb.height),
                    img: Math.round(ib.width) + 'x' + Math.round(ib.height),
                    contained: ib.width <= bb.width + 1 && ib.height <= bb.height + 1}
        }""")
        check('the thumbnail stays inside its square', fits.get('contained') is True, str(fits))

        # THE DELETE BUTTON MUST STILL DELETE. The whole row is a toggle now, so anything
        # that is not a toggle has to be claimed before the row's handler runs — otherwise
        # the x opens the drawer on its way to deleting, or stops working entirely.
        before_rows = panel.evaluate("() => document.querySelectorAll('.item').length")
        panel.click('.item .del')
        panel.wait_for_timeout(1500)
        after_rows = panel.evaluate("() => document.querySelectorAll('.item').length")
        check(
            'the delete button still deletes',
            after_rows == before_rows - 1,
            f'rows before={before_rows} after={after_rows}',
        )

        # CLOSING THE PANEL PUTS THE TOOL AWAY. The overlay lives in the PAGE, so
        # nothing told it the panel had gone: the mode dock stayed on screen with a mode
        # armed, capturing clicks on a page the designer had gone back to using.
        armed_before = sw.evaluate(
            "async (id) => { try { return await chrome.tabs.sendMessage(id, {kind:'overlay-mode', mode:'region'}) }"
            ' catch (e) { return {err: String(e)} } }',
            tab_id,
        )
        check(
            'a mode is armed on the page',
            not (isinstance(armed_before, dict) and armed_before.get('err')),
            str(armed_before)[:120],
        )
        crops_before = sw.evaluate(
            'async () => { const a = await chrome.storage.session.get(null);'
            " return Object.keys(a).filter(k => k.startsWith('varic_crop_')).length }"
        )
        # THE PORT NAMES THE SITE TAB. A docked panel resolves that correctly at load
        # (its active tab IS the site). Opened as a tab, as it must be here, the panel
        # is itself the active tab — so the harness names the site explicitly and then
        # closes the document, which is exactly the disconnect Chrome delivers.
        panel.evaluate("(id) => { chrome.runtime.connect({name: 'varic-panel:' + id}) }", tab_id)
        panel.wait_for_timeout(400)
        panel.close()
        time.sleep(1.8)

        # THE REAL TEST OF DISARM: drag on the page and see whether anything is captured.
        # The mode dock lives in a closed shadow root, so its state cannot be inspected —
        # behaviour is the only honest assertion available, and it is the better one
        # anyway: what matters is that clicks stop being taken, not what a flag says.
        site.bring_to_front()
        site.wait_for_timeout(400)
        vp = site.evaluate('() => ({w: innerWidth, h: innerHeight})')
        site.mouse.move(int(vp['w'] * 0.25), int(vp['h'] * 0.3))
        site.mouse.down()
        site.mouse.move(int(vp['w'] * 0.6), int(vp['h'] * 0.6), steps=14)
        site.wait_for_timeout(250)
        site.mouse.up()
        site.wait_for_timeout(2200)
        crops_after = sw.evaluate(
            'async () => { const a = await chrome.storage.session.get(null);'
            " return Object.keys(a).filter(k => k.startsWith('varic_crop_')).length }"
        )
        check(
            'closing the panel stops the page capturing clicks',
            crops_after == crops_before,
            f'crops before={crops_before} after={crops_after} — a drag was still captured',
        )

        # AND THE DOCK IS GONE, not merely inert. Its host element is the one thing
        # about the overlay that IS visible from the page (the shadow root is closed),
        # so its absence is the check. A disarmed dock left on screen is a control the
        # designer cannot use and did not ask to keep.
        host_gone = site.evaluate("() => document.querySelector('varic-pointer') === null")
        check(
            'the mode dock is removed from the page',
            host_gone is True,
            'varic-pointer is still in the DOM after the panel closed',
        )
    finally:
        ctx.close()

print(f'\n{len(ok)} passed, {len(fail)} failed')
if fail:
    print('FAILED: ' + ', '.join(fail))
    sys.exit(1)
