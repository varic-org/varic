"""The project picker, driven on the unclaimed origin — site_state_e2e.py's third act.

IN ITS OWN FILE because site_state_e2e.py crossed the 500-line ceiling
`infra/scripts/check_file_size.py` enforces. Split at the domain seam the rulebook asks for
rather than by line count: everything here is about ONE surface (the `#psheet` sheet that
replaced the Connect tab in D-A9), and the parent file stays the journey through the four site
states it is named for.

A FLAT PREFIXED SIBLING, not a package — the shape twelve refactor PRs settled on.

WHAT IT PROVES, and none of it is greppable from the bundle: that Connect opens the sheet and
opens NO tab, that the origin is named somewhere on screen (the header only says "Project not
connected"), that the filter takes focus, that Create is outside the listbox — where
type-then-Enter on an empty filter cannot reach it — that Create still opens `/open` carrying
the Site-origins ask, and that Escape returns focus to the control that opened the sheet
rather than stranding it on `<body>`.

`check` and `plain` are the PARENT'S, passed in: there is one tally for the whole run, and a
second copy of the reporter would be a second answer to "did it pass". The parent's `dump` is
NOT reused — it is shaped for the site-state probe dict and would KeyError on this one.
"""

import os
from urllib.parse import parse_qs, urlparse


def drive_picker(ctx, panel, origin, *, check, plain, app, api):
    """Drive the picker on `origin`, which must be the origin the panel is currently on."""
    host = origin.replace('http://', '').replace('https://', '').rstrip('/')
    # IT NO LONGER OPENS A TAB, and that is the change D-A9 made (2026-09-04). Connect
    # used to fire `/open`, the hand-off interstitial, so a human could retype this origin
    # into the desktop app's Settings. It now opens the project picker IN the panel. The
    # tab that still exists is the sheet's own `Create a project` row, and it goes to the
    # same `/open` — with no project_id the desktop parser lands on the projects LIST,
    # which is where a project is made, carrying the Site-origins ask and this origin.
    before_tabs = len(ctx.pages)
    panel.click('#project button[data-site-act="connect"]')
    panel.wait_for_timeout(1200)
    sheet = panel.evaluate(
        """() => {
          const host = document.getElementById('psheet')
          if (!host || host.hidden) return { open: false }
          const rows = [...host.querySelectorAll('.bp-row')]
          return {
            open: true,
            menu: !!host.querySelector('.ps-menu'),
            heading: !!host.querySelector('#psTitle'),
            closeX: !!host.querySelector('#psClose'),
            dimmed: !!host.querySelector('.ps-scrim'),
            create: (host.querySelector('#psNew') || {}).innerText || '',
            createInRows: !!host.querySelector('#psRows #psNew'),
            focused: (document.activeElement || {}).id || '',
            rows: rows.map((r) => r.getAttribute('data-site-act')),
            names: rows.map((r) => r.innerText.trim()),
            msg: (host.querySelector('.bp-msg') || {}).innerText || '',
          }
        }"""
    )
    # NOT the parent's `dump`: that one is shaped for the site-state probe (it reads
    # `dataSite`), and this is a different dict. One reporter, two shapes, is how a
    # diagnostic ends up raising KeyError in the middle of a passing run.
    # A PICTURE, ON DEMAND. Every check here reads the DOM, which cannot answer "does this
    # look like a dropdown" — the question actually asked of it. Off by default so
    # a normal run writes nothing; VARIC_E2E_SHOT=<path> turns it on.
    shot = os.environ.get('VARIC_E2E_SHOT', '')
    if shot:
        panel.screenshot(path=shot)
        print('   wrote %s' % (shot,))
    print('\n   --- PROJECT PICKER, unclaimed origin ---')
    for k in sorted(sheet):
        print('   %-14s = %r' % (k, sheet[k]))
    check(
        'pressing Connect opens the picker IN the panel and opens NO tab',
        sheet['open'] and len(ctx.pages) == before_tabs,
        'sheet=%s; tabs %s -> %s' % (sheet, before_tabs, len(ctx.pages)),
    )
    check(
        'it is a MENU — no heading, no close control, no dimmed backdrop',
        sheet.get('menu')
        and not sheet.get('heading')
        and not sheet.get('closeX')
        and not sheet.get('dimmed'),
        'menu=%s heading=%s closeX=%s dimmed=%s — all three of those were the bottom '
        "sheet's chrome and made it read as an anchored panel rather than a dropdown. "
        'The origin moved to the confirm modal, which is when it actually matters.'
        % (sheet.get('menu'), sheet.get('heading'), sheet.get('closeX'), sheet.get('dimmed')),
    )
    check(
        'the filter has focus, which is what makes the sheet keyboard-drivable',
        sheet.get('focused') == 'psFilter',
        'document.activeElement is #%r' % (sheet.get('focused'),),
    )
    check(
        'Create a project is present and is NOT a row — as an option it would be the top '
        'match on an empty filter, and type-then-Enter would open a tab',
        'Create a project' in (sheet.get('create') or '') and not sheet.get('createInRows'),
        '#psNew=%r, inside #psRows=%s' % (sheet.get('create'), sheet.get('createInRows')),
    )
    check(
        "the picker lists the live account's projects (or says why it cannot)",
        len(sheet.get('rows') or []) > 0 or (sheet.get('msg') or '') != '',
        'rows=%s names=%s msg=%r' % (sheet.get('rows'), sheet.get('names'), sheet.get('msg')),
    )

    # ---- 3b. THE ONE CONTROL THAT STILL LEAVES ------------------------------------
    # Nothing answers `varic://` in this Chromium, so what is read is the page's OWN
    # honesty: the destination at once, Download once the settle window has passed.
    panel.click('#psheet #psNew')
    want = 'Opening Varic to create a project'
    seen, last = None, ''
    for _ in range(15):
        panel.wait_for_timeout(100)
        last = panel.evaluate("() => (document.getElementById('status') || {}).innerText || ''")
        if seen is None and last.startswith(want):
            seen = last
    opened = [pg for pg in ctx.pages if urlparse(pg.url).path == '/open']
    landed = opened[0].url if opened else '(no tab opened)'
    q = {k: v[0] for k, v in parse_qs(urlparse(landed).query).items()} if opened else {}
    check(
        'Create a project opens /open carrying the Site-origins ask and THIS origin',
        len(opened) > 0
        and q.get('tab') == 'settings'
        and q.get('section') == 'siteorigins'
        and q.get('origin') == origin,
        'landed on %s — decoded %s' % (landed, q),
    )
    check(
        'the panel says it is opening Varic to CREATE, not to claim',
        seen is not None,
        '#status read %r%s' % (seen or last, '' if seen else ' — never began %r' % (want,)),
    )
    ob = plain(opened[0].inner_text('body')) if opened else ''
    obtn = opened[0].locator('button:has-text("Open varic")').count() if opened else 0
    check(
        'the hand-off page says where it is taking you, and offers Open varic',
        'Opening varic' in ob and 'Site origins' in ob and host in ob and obtn > 0,
        'Open varic buttons=%s; body %r' % (obtn, ob[:300]),
    )
    if opened:
        opened[0].wait_for_timeout(2600)
    ob2 = plain(opened[0].inner_text('body')) if opened else ''
    dbtn = opened[0].locator('button:has-text("Download varic")').count() if opened else 0
    check(
        'and once nothing answered the scheme it admits it and offers the download',
        'Still here?' in ob2 and dbtn > 0,
        'Download varic buttons=%s; body %r' % (dbtn, ob2[:300]),
    )
    for pg in opened:
        pg.close()

    # ESCAPE CLOSES IT, and focus comes back to the control that opened it — a modal that
    # strands focus on <body> is a modal a keyboard user cannot leave.
    #
    # THE SITE TAB STAYS ACTIVE, and that is not a detail. `panel.bring_to_front()` here cost
    # a false failure: the panel then points at ITSELF, a chrome-extension:// document is not
    # an http(s) origin, so the site state goes `blocked`, the header re-renders as "Varic
    # can't run here" and #cxConnect no longer exists to receive focus. The whole harness's
    # idiom is that the panel is a background tab and the SITE tab is the active one.
    #
    # So the key is DISPATCHED into the panel document rather than typed. It bubbles from the
    # filter to the sheet host, which is where the handler lives, and it does not require the
    # tab to be frontmost. What that does NOT cover is Chrome's own key routing; that is the
    # cost of testing a background tab, and it is named here rather than hidden.
    site_tab = next((pg for pg in ctx.pages if pg.url.startswith(origin)), None)
    if site_tab is not None:
        site_tab.bring_to_front()
    panel.wait_for_timeout(1500)
    # The trip through /open may have closed the sheet (any state that is not `unconnected`
    # shuts it). Re-open if so, so Escape is tested against an open sheet either way.
    if panel.evaluate("() => (document.getElementById('psheet') || {}).hidden !== false"):
        panel.click('#project button[data-site-act="connect"]')
        panel.wait_for_timeout(1200)
    reopened = not panel.evaluate(
        "() => (document.getElementById('psheet') || {}).hidden !== false"
    )
    panel.evaluate(
        """() => {
          const el = document.getElementById('psFilter')
          if (el) el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
        }"""
    )
    panel.wait_for_timeout(700)
    after = panel.evaluate(
        """() => ({
          hidden: (document.getElementById('psheet') || {}).hidden !== false,
          focused: (document.activeElement || {}).id || '',
          opener: !!document.getElementById('cxConnect'),
          site: (document.getElementById('project') || {}).getAttribute('data-site') || '',
        })"""
    )
    check(
        'Escape closes the picker and returns focus to Connect',
        reopened and after['hidden'] and after['focused'] == 'cxConnect',
        'sheet was open before Escape=%s; after: hidden=%s activeElement=#%r '
        '#cxConnect present=%s data-site=%r'
        % (reopened, after['hidden'], after['focused'], after['opener'], after['site']),
    )


def drive_attach(ctx, panel, origin, *, check, app, api):
    """THE ACTUAL FEATURE: press a project and watch the site become connected.

    Everything above this proves the picker OPENS. This proves it WORKS, and it is the half a
    bundle grep and a unit test cannot reach — the 201 goes to the real API, and what is
    asserted afterwards is that the panel re-asked and the SERVER said connected. The whole
    design refuses to write "connected" from the 201 alone (R205: a name nobody checked), so a
    test that stopped at the 201 would pass against exactly the implementation that rule
    forbids.

    TWO PRESSES, NOT ONE. A row press only asks; the write is behind the confirm's own button
    (the extension can claim and deliberately cannot release, so a misclick in a list where two
    projects may share a name is not recoverable from in here). The gate
    is asserted with a NEGATIVE — the site is still unconnected while the question is up —
    because a regression that skipped the confirm would reach an identical end state and pass
    every other check in this function.

    IT MUTATES SHARED STATE, so it releases the claim in a `finally`. Without that a second
    run finds this origin connected, and the entire "unclaimed origin" act above it — nine
    checks — fails for a reason that has nothing to do with the code under test. The release
    goes through the SESSION route, which is the only one that can: the extension token
    deliberately cannot detach (D-A9's narrowing), so the teardown proves that too, by having
    to use a different door.
    """
    attached = False
    try:
        if panel.evaluate("() => (document.getElementById('psheet') || {}).hidden !== false"):
            panel.click('#project button[data-site-act="connect"]')
            panel.wait_for_timeout(1200)
        first = panel.evaluate(
            """() => {
              const r = document.querySelector('#psRows .bp-row')
              if (!r) return { act: '', name: '' }
              const n = r.querySelector('.ps-n')
              return { act: r.getAttribute('data-site-act'), name: n ? n.innerText.trim() : '' }
            }"""
        )
        row = first['act']
        check(
            'the picker has a project to press',
            row.startswith('project:'),
            'first row data-site-act=%r' % (row,),
        )
        if not row.startswith('project:'):
            return
        panel.click('#psheet .bp-row')
        panel.wait_for_timeout(900)

        # ---- THE CONFIRM GATE ---------------------------------------------------------
        # A row press ASKS; it does not write. This block is the proof, and the assertion
        # that matters most is the negative one: the site is still unconnected while the
        # question is on screen. Without it a regression that skipped straight to the POST
        # would still pass every check below, because the end state would be identical.
        cf = panel.evaluate(
            """() => {
              const b = document.querySelector('#psheet .ps-modal')
              return {
                up: !!b,
                dialog: b ? b.getAttribute('role') : '',
                modal: b ? b.getAttribute('aria-modal') : '',
                scrim: !!document.querySelector('#psheet .ps-scrim'),
                text: b ? b.innerText : '',
                go: !!document.getElementById('psGo'),
                input: (document.getElementById('psOrigin') || {}).value || '',
                cancel: !!document.querySelector('[data-site-act="project:cancel"]'),
                menu: !!document.querySelector('#psheet .ps-menu'),
                rows: document.querySelectorAll('#psheet .bp-row').length,
                focused: (document.activeElement || {}).id || '',
                site: (document.getElementById('project') || {}).getAttribute('data-site') || '',
              }
            }"""
        )
        shot = os.environ.get('VARIC_E2E_SHOT_MODAL', '')
        if shot:
            panel.screenshot(path=shot)
            print('   wrote %s' % (shot,))
        print('\n   --- CONFIRM MODAL ---')
        for k in sorted(cf):
            print('   %-8s = %r' % (k, cf[k]))
        check(
            'a row press opens a confirm and writes NOTHING yet',
            cf['up'] and cf['site'] == 'unconnected',
            'confirm up=%s, data-site=%r (must still be unconnected — nothing sent)'
            % (cf['up'], cf['site']),
        )
        check(
            'and it is a REAL modal — dialog role, aria-modal, and a scrim',
            cf['dialog'] == 'dialog' and cf['modal'] == 'true' and cf['scrim'],
            'role=%r aria-modal=%r scrim=%s' % (cf['dialog'], cf['modal'], cf['scrim']),
        )
        check(
            'the confirm names both the site and the project THAT WAS PRESSED',
            # THE ORIGIN IS IN THE FIELD, NOT THE PROSE, since it became editable — an
            # innerText check silently stopped covering it the moment that changed, which is
            # exactly what this run caught.
            cf['input'] == origin and first['name'].lower() in cf['text'].lower(),
            # The project is read off the row rather than hardcoded: this account's first
            # project is not a fixture, and naming one passes only until somebody adds another.
            'pressed %r; #psOrigin=%r (want %r); confirm read %r'
            % (first['name'], cf['input'], origin, cf['text']),
        )
        check(
            'the menu is gone entirely, so the only answers on screen are its two',
            cf['rows'] == 0 and not cf['menu'] and cf['go'] and cf['cancel'],
            'menu still up=%s, rows drawn=%s, Connect=%s, Cancel=%s'
            % (cf['menu'], cf['rows'], cf['go'], cf['cancel']),
        )
        check(
            'the origin is an EDITABLE field, pre-filled with the exact origin',
            cf['input'] == origin,
            '#psOrigin holds %r, expected the exact origin %r — the safe value has to be the '
            'default, with a wildcard a deliberate edit' % (cf['input'], origin),
        )
        check(
            'and it takes focus, so Enter answers THIS question',
            cf['focused'] == 'psGo',
            'document.activeElement is #%r — left on the filter, Enter would pick a row '
            'instead of answering the confirm' % (cf['focused'],),
        )
        if not cf['up']:
            return
        panel.click('#psheet #psGo')
        attached = True
        panel.wait_for_timeout(3500)
        after = panel.evaluate(
            """() => ({
              hidden: (document.getElementById('psheet') || {}).hidden !== false,
              site: (document.getElementById('project') || {}).getAttribute('data-site') || '',
              header: (document.getElementById('project') || {}).innerText || '',
              dest: (document.getElementById('dest') || {}).innerText || '',
              status: (document.getElementById('status') || {}).innerText || '',
            })"""
        )
        print('\n   --- AFTER PRESSING A PROJECT ---')
        for k in sorted(after):
            print('   %-8s = %r' % (k, after[k]))
        check(
            'confirming closes the picker',
            after['hidden'],
            '#psheet hidden=%s' % (after['hidden'],),
        )
        check(
            'and the panel now says the site is CONNECTED — asked of the server, not assumed',
            after['site'] == 'connected',
            'data-site=%r header=%r' % (after['site'], after['header']),
        )
        check(
            'the header carries the tick and this origin',
            '✓' in after['header'] and origin.split('//')[-1] in after['header'],
            '#project rendered %r' % (after['header'],),
        )
        check(
            'the destination card comes back and names the repo the build will open in',
            'PR into' in after['dest'] and after['dest'].strip() != '',
            '#dest rendered %r' % (after['dest'],),
        )
        check(
            'and the status line names the project it was connected to',
            'now builds into' in after['status'],
            '#status rendered %r' % (after['status'],),
        )
    finally:
        if attached:
            freed = _release(ctx, origin, app=app, api=api)
            # HAND THE ACTIVE TAB BACK TO THE SITE. `_release` opens a page and closes it, and
            # Chrome then activates whichever tab it likes — often the PANEL, which makes the
            # panel point at its own chrome-extension:// document and go `blocked`. The next
            # act in site_state_e2e.py reads the panel on a claimed origin and fails four
            # checks for a reason that has nothing to do with the code. It passed the first
            # time this ran, which is exactly what a focus race looks like.
            back = next((pg for pg in ctx.pages if pg.url.startswith(origin)), None)
            if back is not None:
                back.bring_to_front()
                panel.wait_for_timeout(800)
            check(
                'teardown: the claim is released through the SESSION route, so a re-run starts '
                'clean (the extension token deliberately cannot do this)',
                freed is True,
                'release returned %r — if this is not True, %s is still claimed and the next '
                'run of this file will fail in its unclaimed-origin act' % (freed, origin),
            )


def _release(ctx, origin, *, app, api):
    """Delete the claim on `origin` via the session-auth route, from a page on the app origin.

    Cross-origin to `api`, which is why it needs `credentials: 'include'` — CORS_ALLOW_CREDENTIALS
    is on and 5175 is in CORS_ALLOWED_ORIGINS. The session cookie reaches it because cookies
    ignore PORT: the login was against a different port on the same host.

    AND IT NEEDS THE CSRF PAIR, which cost a 403 the first time. `SessionAuth(csrf=False)` turns
    off NINJA's check, not Django's `CsrfViewMiddleware` — so an unsafe method still needs
    `X-CSRFToken` matching the `csrftoken` cookie. The app's own axios does this invisibly
    (`xsrfCookieName`/`xsrfHeaderName`), and `services/axios.ts:39` has a `csrfHeaders()` helper
    for exactly the hand-rolled fetches that inherit none of it. This is one of those.
    """
    page = ctx.new_page()
    try:
        page.goto(app, wait_until='domcontentloaded')
        return page.evaluate(
            r"""async ([api, origin]) => {
              const opts = { credentials: 'include' }
              const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]*)/)
              if (!m) return 'no csrftoken cookie — cannot make an unsafe request'
              const csrf = { 'X-CSRFToken': decodeURIComponent(m[1]) }
              const ps = await fetch(api + '/api/devtools/projects/', opts)
              if (!ps.ok) return 'projects ' + ps.status
              for (const p of await ps.json()) {
                const rs = await fetch(api + '/api/devtools/projects/' + p.id + '/site-origins/', opts)
                if (!rs.ok) continue
                for (const row of await rs.json()) {
                  if (row.origin !== origin) continue
                  const d = await fetch(api + '/api/devtools/site-origins/' + row.id + '/',
                                        { method: 'DELETE', credentials: 'include', headers: csrf })
                  if (!d.ok) return 'delete ' + d.status
                  return true
                }
              }
              return 'no claim found for ' + origin
            }""",
            [api, origin],
        )
    finally:
        page.close()
