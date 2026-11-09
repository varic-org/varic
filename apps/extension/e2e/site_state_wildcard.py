"""Wildcard site origins, driven in a real browser — site_state_e2e.py's fourth act.

IN ITS OWN FILE because site_state_picker.py crossed the 500-line ceiling
`infra/scripts/check_file_size.py` enforces. Split at the domain seam the rulebook asks for
rather than by line count: everything here is about ONE claim shape, and the sibling stays
about the picker and the single-origin attach.

`_release` is the PICKER'S — the teardown is identical (session route, CSRF pair, because the
extension token deliberately cannot detach) and a second copy would be a second thing to fix
the day that route changes.
"""

from site_state_picker import _release

#: A base the harness owns by convention. Nothing resolves in DNS and nothing needs to: what
#: is under test is a PATTERN travelling from the confirm to the database and back through
#: `resolve_origin`, not a page load.
WILDCARD_BASE = 'varic-e2e.test'
WILDCARD_PATTERN = f'http://*.{WILDCARD_BASE}'


def drive_wildcard(ctx, panel, origin, *, check, app, api):
    """CLAIM A WILDCARD FROM THE CONFIRM, then prove it covers a host nobody claimed exactly.

    THIS IS THE HALF NO UNIT TEST REACHES. `devtools.tests.test_origin_match` checks the matching
    rule exhaustively, but that proves the RULE, not the WIRING: that the panel sends what the
    designer typed rather than the origin it opened with, that the server stores the pattern,
    and that a later question about a DIFFERENT host resolves through it. The motivating
    case is exactly that — `uf-1234.example.com` and `uf-1236.example.com` are one claim.

    THE RESOLVE IS ASKED THROUGH THE SERVICE WORKER, which is the real path and the only one
    that carries the bearer token: panel -> `chrome.runtime.sendMessage({kind:'site'})` ->
    worker -> `/extension/site/` -> `resolve_origin`. A page cannot read that token, and a
    session-auth shortcut would have exercised a different authorization class than the one
    the panel actually uses.
    """
    claimed = False
    try:
        # START FROM A CLEAN PANEL. The act before this one attached the origin and then
        # released it through the API — and the panel has no way to know that happened. A
        # `connected` answer IS cached (siteAction.remember caches everything except
        # `unconnected`, deliberately), so the header still shows the tick and there is no
        # Connect control to press. Reloading the panel drops that in-memory map; the token
        # lives in chrome.storage.session and survives, so the sign-in does not have to be
        # redone.
        site_tab = next((pg for pg in ctx.pages if pg.url.startswith(origin)), None)
        if site_tab is not None:
            site_tab.bring_to_front()
        panel.reload()
        panel.wait_for_timeout(3000)
        state = panel.evaluate(
            "() => (document.getElementById('project') || {}).getAttribute('data-site') || ''"
        )
        check(
            'the panel is back to unconnected, so a wildcard can be claimed from scratch',
            state == 'unconnected',
            'data-site=%r after reload — the previous act left a claim behind, or the panel '
            'has not re-pointed at %s yet' % (state, origin),
        )
        if state != 'unconnected':
            return
        if panel.evaluate("() => (document.getElementById('psheet') || {}).hidden !== false"):
            panel.click('#project button[data-site-act="connect"]')
            panel.wait_for_timeout(1200)
        if not panel.evaluate("() => !!document.querySelector('#psRows .bp-row')"):
            check('a project to claim the wildcard for', False, 'no rows in the picker')
            return
        panel.click('#psheet .bp-row')
        panel.wait_for_timeout(900)
        panel.fill('#psheet #psOrigin', WILDCARD_PATTERN)
        panel.wait_for_timeout(200)
        panel.click('#psheet #psGo')
        claimed = True
        panel.wait_for_timeout(3000)

        stored = _origins(ctx, app=app, api=api)
        print('\n   --- WILDCARD ---')
        print('   claimed  = %r' % (WILDCARD_PATTERN,))
        print('   stored   = %r' % (stored,))
        check(
            'the confirm claimed the PATTERN the designer typed',
            WILDCARD_PATTERN in stored,
            'claims now %s — wanted %r' % (stored, WILDCARD_PATTERN),
        )
        check(
            'and NOT the origin the panel happened to be open on',
            origin not in stored,
            'claims now %s — %r must not have been written' % (stored, origin),
        )

        covered = _site(panel, f'http://uf-1234.{WILDCARD_BASE}')
        deeper = _site(panel, f'http://a.b.{WILDCARD_BASE}')
        bare = _site(panel, f'http://{WILDCARD_BASE}')
        print('   covered  = %r' % (covered,))
        print('   deeper   = %r' % (deeper,))
        print('   bare     = %r' % (bare,))
        check(
            'a host under the pattern resolves through it — ONE claim, many hosts',
            covered.get('ok') is True,
            'uf-1234.%s -> %r; uf-1234 and uf-1236 are one claim' % (WILDCARD_BASE, covered),
        )
        check(
            'a host TWO labels down does not — a wildcard covers exactly one label',
            deeper.get('ok') is not True,
            'a.b.%s -> %r (must not be covered)' % (WILDCARD_BASE, deeper),
        )
        check(
            'and the bare domain does not — that is a separate claim',
            bare.get('ok') is not True,
            '%s -> %r (must not be covered)' % (WILDCARD_BASE, bare),
        )
    finally:
        if claimed:
            freed = _release(ctx, WILDCARD_PATTERN, app=app, api=api)
            check(
                'teardown: the wildcard claim is released, so a re-run starts clean',
                freed is True,
                'release returned %r — %r may still be claimed' % (freed, WILDCARD_PATTERN),
            )


def _site(panel, origin):
    """Ask the worker which project owns `origin` — the panel's own question, real token."""
    return panel.evaluate(
        "async (o) => chrome.runtime.sendMessage({ kind: 'site', origin: o })", origin
    )


def _origins(ctx, *, app, api):
    """Every origin the caller's projects currently claim, read from the live API."""
    page = ctx.new_page()
    try:
        page.goto(app, wait_until='domcontentloaded')
        return page.evaluate(
            r"""async (api) => {
              const opts = { credentials: 'include' }
              const ps = await fetch(api + '/api/devtools/projects/', opts)
              if (!ps.ok) return ['projects ' + ps.status]
              const out = []
              for (const p of await ps.json()) {
                const rs = await fetch(api + '/api/devtools/projects/' + p.id + '/site-origins/', opts)
                if (!rs.ok) continue
                for (const row of await rs.json()) out.push(row.origin)
              }
              return out
            }""",
            api,
        )
    finally:
        page.close()
