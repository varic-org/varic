"""What the branch picker looks like from outside, lifted out of `branch_pick_e2e.py`.

SPLIT AT THE 500-LINE CEILING, which `infra/scripts/check_file_size.py` enforces in
pre-commit and in CI. The suite reached 664 lines because the sheet has more states than the
inline list it replaced — a filter, a keyboard cursor, an empty result, a truncated list and a
fetch that failed — and each is a check plus the evidence a human would need to argue with it.

WHAT LIVES HERE: the DOM probe and the small acts that drive it. WHAT DOES NOT: a single
`check`. The assertions stay in the suite, because a reader chasing a red line should find the
claim and the reason it is made in one file. This module only knows how to look and to type.

`check`/`skipped` are NOT imported here for the same reason `browser_e2e_devtools.py` takes
them as arguments: every script in this directory hand-rolls its own pair around its own
counters, and importing one would quietly merge two scripts' tallies.
"""

import pathlib
import sys
from contextlib import contextmanager

from e2e_server import choose_server

EXT = str(pathlib.Path('apps/extension/dist').resolve())

COMMIT = 'Meta+Enter' if sys.platform == 'darwin' else 'Control+Enter'
SELECT_ALL = 'Meta+a' if sys.platform == 'darwin' else 'Control+a'
FILTER_VALUE = "() => { const f = document.getElementById('bsFilter'); return f ? f.value : '' }"

# How long a typed filter may take to come back: `branchAction.FILTER_MS` (250ms, mirrored as a
# comment because this script cannot import a TypeScript constant) plus one LIVE GitHub round
# trip through the route, which deliberately bypasses its cache. Nothing here waits the budget
# out — it is a deadline on a condition, which is the whole point of `type_filter` below.
SEARCH_MS = 8000

# WHETHER THE SHEET IS STILL WAITING ON THE SERVER. `Searching all branches…` is the note
# `branchNotice.searchNote` renders for exactly as long as a reply is owed, so it is the panel's
# own answer to "has the search settled" and not a guess about timing.
#
# IT IS ALSO THE ONLY POSITIVE PROOF THE REMOTE LEG RAN on a repo small enough to fit inside the
# page the picker loads. The server now answers the SAME substring question the local filter
# does, so no row and no sentence can be traced to it by content — but this note is set
# synchronously on the keystroke and can only be CLEARED by a reply landing (see
# `branchAction.onFilter` / `search`). Present, then gone, with the same text still in the box,
# is a round trip that happened.
SHEET_STATE = """() => {
  const host = document.getElementById('sheet')
  const f = document.getElementById('bsFilter')
  const msgs = host ? Array.from(host.querySelectorAll('.bp-msg')).map((p) => p.innerText) : []
  return {
    value: f ? f.value : null,
    searching: msgs.some((m) => m.includes('Searching all branches')),
    // A SEARCH THAT FAILED IS SETTLED TOO, and it is not the same as one that came back empty.
    // Without this the two are indistinguishable to `type_filter`, so a transient GitHub
    // failure fails whichever copy check happens to come next, under that check's name.
    failed: msgs.some((m) => m.includes("Couldn't search all branches")),
    msgs: msgs,
    drawn: host ? host.querySelectorAll('.bp-row').length + msgs.length : 0,
  }
}"""

PROBE = """() => {
  const d = document.getElementById('dest')
  const code = document.getElementById('branchName')
  const ch = document.getElementById('chBranch')
  // The `.bp-warn` paragraph was cut for space on 2026-08-26; the callout moved ONTO the
  // chip (`picked off`, with the sentence in `title`). Read the title, not a paragraph.
  const warn = code ? code.getAttribute('title') : null
  // THE PICKER IS A MODAL SHEET NOW, in its own slot. It used to be a `.bp` block inside #dest,
  // which is aria-live="polite" — so every open read the whole list out to a screen reader and
  // left focus on the button. `destRows` below is what pins that it did not creep back.
  const host = document.getElementById('sheet')
  const dialog = host ? host.querySelector('[role="dialog"]') : null
  const open = !!dialog && host.hidden === false
  const label = dialog ? document.getElementById(dialog.getAttribute('aria-labelledby') || '') : null
  const filter = document.getElementById('bsFilter')
  const rows = open ? Array.from(host.querySelectorAll('.bp-row')) : []
  const at = document.activeElement
  return {
    destText: d ? d.innerText : null,
    branch: code ? code.textContent : null,
    branchPicked: code ? code.classList.contains('picked') : null,
    branchOff: code ? code.classList.contains('off') : null,
    chExpanded: ch ? ch.getAttribute('aria-expanded') : null,
    warnText: warn,
    pickOpen: open,
    destRows: d ? d.querySelectorAll('.bp-row').length : null,
    dialogRole: dialog ? dialog.getAttribute('role') : null,
    dialogModal: dialog ? dialog.getAttribute('aria-modal') : null,
    dialogLabel: label ? label.textContent : null,
    filterValue: filter ? filter.value : null,
    activeRow: filter ? filter.getAttribute('aria-activedescendant') : null,
    focusId: at ? at.id : null,
    msgs: open ? Array.from(host.querySelectorAll('.bp-msg')).map((p) => p.innerText) : [],
    rows: rows.map((b) => ({
      act: b.getAttribute('data-site-act'),
      name: b.querySelector('.bp-n') ? b.querySelector('.bp-n').textContent : b.textContent,
      current: b.getAttribute('aria-current'),
      selected: b.getAttribute('aria-selected'),
      tag: b.querySelector('.bp-tag') ? b.querySelector('.bp-tag').textContent : null,
      w: Math.round(b.getBoundingClientRect().width),
      h: Math.round(b.getBoundingClientRect().height),
    })),
    status: (document.getElementById('status') || {}).innerText || null,
    ver: (document.getElementById('ver') || {}).textContent || null,
  }
}"""


def type_filter(panel, text, ms=SEARCH_MS):
    """Type into the sheet's filter the way a designer does, then WAIT FOR THE SEARCH TO SETTLE.

    NOT `locator.fill()`: the whole claim being tested is that the input has focus the moment
    the sheet opens, so a helper that focuses it first would test itself. The panel tab is
    deliberately NOT brought to the front (the harness keeps the SITE tab active, because the
    panel reads the active tab's draft) — CDP delivers the keys to this target regardless.

    AND NOT A FLAT SLEEP EITHER, which is what the second half of this used to be. What is
    typed is DEBOUNCED TO THE SERVER now, so 500ms landed inside the window where the reply
    was still out: the sheet read "Searching all branches for…", and every assertion about
    the settled copy below was a race against a debounce rather than a check. A flaky e2e is
    worse than a failing one, so the wait is on the panel's own searching state clearing.

    The deadline is not silent. Nothing is raised — the check that follows should be the thing
    that fails, with the sheet dumped beside it — but a search that never came back is printed,
    because "the assertion is wrong" and "the reply never arrived" are different repairs.
    """
    panel.keyboard.type(text, delay=25)
    for _ in range(max(1, ms // 100)):
        state = panel.evaluate(SHEET_STATE)
        if state['value'] == text and not state['searching'] and state['drawn'] > 0:
            if state['failed']:
                # SAID OUT LOUD, because the check that follows is about the COPY and will fail
                # under its own name for a reason that is not its own. Seen once in five runs
                # on 2026-09-02: the upstream search failed, the sheet correctly said so, and
                # "a filter that matches nothing says so" reported the mismatch as if the
                # sentence were wrong. The panel was right; the search never landed.
                print(f'   [SEARCH FAILED] {text!r} settled on a failure — {state["msgs"]}')
            return
        panel.wait_for_timeout(100)
    print(f'   [SLOW] {text!r} never settled in {ms}ms — {panel.evaluate(SHEET_STATE)}')


def clear_filter(panel):
    """Empty the filter, and PROVE it is empty before moving on.

    A fixed forty backspaces looked like enough and was not: these branch names are 47
    characters, so `feat/ap` was left behind and every check after it was measuring a filter
    nobody had set — including the one that then typed on top of it and chose nothing.
    """
    panel.keyboard.press(SELECT_ALL)
    panel.keyboard.press('Backspace')
    for _ in range(12):
        panel.wait_for_timeout(150)
        if panel.evaluate(FILTER_VALUE) == '':
            break
        for _ in range(10):
            panel.keyboard.press('Backspace')
    panel.wait_for_timeout(400)


def settle(panel, site, sw, ms=2600):
    """Point the panel at the site tab and let it repaint. site_state_e2e.py's helper."""
    site.bring_to_front()
    panel.wait_for_timeout(400)
    sw.evaluate(
        "async () => { try { await chrome.runtime.sendMessage({kind:'draft-changed'}) } catch (e) {} }"
    )
    panel.wait_for_timeout(ms)
    return panel.evaluate(PROBE)


def worker(ctx):
    """The extension's service worker, once Chrome has got around to starting it."""
    page = ctx.new_page()
    page.goto('about:blank')
    for _ in range(150):
        if ctx.service_workers:
            page.close()
            return ctx.service_workers[0]
        page.wait_for_timeout(200)
    page.close()
    raise SystemExit('no service worker')


def boot(ctx, claimed, app):
    """Everything before the first branch assertion: the worker, the claimed site, the panel,
    and a session signed in through the panel's own button.

    SHARED BY TWO SUITES (`branch_pick_e2e.py`, `branch_search_e2e.py`) because setup written
    twice is setup that rots in one copy. It returns the evidence rather than asserting on it —
    `first` is the settled state the LOCAL-build check reads, `token` is what sign_in saw — so
    every claim still lives in a suite next to the reason it is made.
    """
    sw = worker(ctx)
    choose_server(sw, app)  # R730: no build has a server; a designer names it once
    sw.evaluate(
        "async () => chrome.storage.session.remove(['varic_extension_token','varic_account'])"
    )
    site = ctx.new_page()
    site.goto(claimed, wait_until='domcontentloaded')
    site.wait_for_timeout(700)
    tab = sw.evaluate(
        'async () => (await chrome.tabs.query({active: true, currentWindow: true}))[0].id'
    )
    panel = ctx.new_page()
    panel.on('pageerror', lambda e: print(f'   [PANEL ERROR] {str(e)[:220]}'))
    panel.goto(f'chrome-extension://{sw.url.split("/")[2]}/panel/panel.html')
    panel.wait_for_timeout(1200)
    first = settle(panel, site, sw)
    token = sign_in(ctx, panel, sw, app)
    for pg in [pg for pg in ctx.pages if '/extension/connect' in pg.url]:
        pg.close()
    return {'sw': sw, 'site': site, 'tab': tab, 'panel': panel, 'first': first, 'token': token}


def marking_screen(panel, site, sw, claimed):
    """Onto the screen the destination card is actually laid out on.

    The panel opens on the session list, where `#workScreen` is `hidden` — so the card is in the
    DOM with zero layout and every geometry check reads 0x0, measuring the test rather than the
    panel.
    """
    site.goto(claimed, wait_until='domcontentloaded')
    site.wait_for_timeout(900)
    panel.evaluate(
        "() => { const b = document.getElementById('markBtn'); if (b && b.offsetParent) b.click() }"
    )
    panel.wait_for_timeout(700)
    return settle(panel, site, sw, 3200)


def live_branches(sw, api, origin, q=''):
    """`GET /extension/branches/` — the LIVE list, or the live answer for a typed filter `q`.

    From the WORKER because that is the only context that can read the token
    (`chrome.storage.session` is pinned to TRUSTED_CONTEXTS), and it is the same request the
    panel makes — so the rows on screen are checked against the live API rather than against a
    fixture that would pass over a picker rendering a hard-coded list.
    """
    return sw.evaluate(
        """async ([api, origin, q]) => {
        const g = await chrome.storage.session.get('varic_extension_token')
        const r = await fetch(api + '/api/devtools/extension/branches/?origin=' +
            encodeURIComponent(origin) + '&q=' + encodeURIComponent(q),
            {headers: {Authorization: 'Bearer ' + g.varic_extension_token}})
        let body = null
        try { body = await r.json() } catch (e) { body = {parse: String(e)} }
        return {status: r.status, body}
    }""",
        [api, origin, q],
    )


def brief(names, keep=6):
    """A readable stand-in for a branch list in an assertion's detail line.

    A 346-branch repo turned every `check` detail into a 12,000-character paragraph, and two of
    them printed the whole list twice. The output is the only thing anyone reads when this suite
    fails, so an unreadable pass is nearly as bad as a wrong one: the real failure scrolls past.
    Keeps the head, and says how many it dropped rather than pretending it showed everything.
    """
    names = list(names)
    if len(names) <= keep:
        return repr(names)
    return f'{names[:keep]!r} +{len(names) - keep} more (of {len(names)})'


def live_site(sw, api, origin):
    """`GET /extension/site/` — which project actually owns this origin, and its repo.

    ASKED RATHER THAN ASSUMED. The suite used to carry `REPO = 'octocat/demo-site'`
    as a module constant, which made "the card names the repo" a claim about ONE person's
    fixture: point the harness at any other project and the check fails while the panel is
    perfectly correct. The origin is the input to this whole feature, so the project behind it
    is something to read from the same API the panel reads.
    """
    return sw.evaluate(
        """async ([api, origin]) => {
        const g = await chrome.storage.session.get('varic_extension_token')
        const r = await fetch(api + '/api/devtools/extension/site/?origin=' +
            encodeURIComponent(origin),
            {headers: {Authorization: 'Bearer ' + g.varic_extension_token}})
        let body = null
        try { body = await r.json() } catch (e) { body = {parse: String(e)} }
        return {status: r.status, body}
    }""",
        [api, origin],
    )


def await_rows(panel, want=None, tries=40):
    """Wait for the sheet to actually hold rows, instead of sleeping and hoping.

    WHY THIS IS NOT A `wait_for_timeout`. Re-opening the picker DROPS the cached list and asks
    again on purpose (`branchAction.act`: a picker that cannot see a branch cut a minute ago is
    the reason people stop trusting pickers), so the first paint after a re-open is
    "Reading the branches…" with zero rows. The unfiltered list is three live GitHub pages, which
    routinely takes longer than the 1500ms the suite used to sleep — so the flat wait made a
    correct panel look empty, and would have made a genuinely broken one look merely slow.
    """
    for _ in range(tries):
        s = panel.evaluate(PROBE)
        rows = len(s['rows'])
        if rows > 0 and (want is None or rows == want):
            return s
        panel.wait_for_timeout(500)
    return panel.evaluate(PROBE)


@contextmanager
def broken_token(sw):
    """Make the SEARCH fail at the server, then put the real token back.

    A failure has to come from somewhere real, and there is no longer a string that produces
    one: `q` is a GraphQL variable now, so the route has nothing to reject but a `q` over
    `BRANCH_MAX_LEN`, which the panel answers itself without asking. Swapping the bearer for
    junk fails the one request
    the sheet makes while it is open and touches nothing else — `auth.authorize` re-reads storage
    per request and no 401 clears it, so the swap is reversible and the panel is whole after.
    """
    real = sw.evaluate(
        "async () => (await chrome.storage.session.get('varic_extension_token'))"
        '.varic_extension_token'
    )
    sw.evaluate("async () => chrome.storage.session.set({varic_extension_token: 'not-a-token'})")
    try:
        yield
    finally:
        sw.evaluate('async (t) => chrome.storage.session.set({varic_extension_token: t})', real)


def stored_site(sw, tab_id):
    """The site pointer on the draft the CONTENT SCRIPT persisted — i.e. what `toPacket` ships.

    Read from the worker because `chrome.storage.session` is pinned to TRUSTED_CONTEXTS: a
    content script cannot read it and neither can a page, which is the property the whole
    background/content split exists to hold.
    """
    return sw.evaluate(
        """async (tabId) => {
        const key = 'varic_draft_' + tabId
        const got = await chrome.storage.session.get(key)
        const draft = got[key]
        return draft ? {site: draft.site, entries: (draft.entries || []).length} : null
    }""",
        tab_id,
    )


def mark(site, testid, words):
    """One mark, the way a designer makes it — sessions_e2e.py's helper, verbatim in spirit.

    RAW POINTER, never locator.click(): the overlay's hit layer intercepts pointer events on
    purpose, so Playwright's actionability check correctly refuses to click 'through' it.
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


def arm_pick(panel):
    """Arm Pick, whatever state the row claims to be in — sessions_e2e.py's helper."""
    for _ in range(3):
        if panel.locator('#m-pick').get_attribute('aria-pressed') != 'true':
            panel.evaluate("() => document.getElementById('m-pick').click()")
            panel.wait_for_timeout(700)
        else:
            panel.evaluate("() => document.getElementById('m-pick').click()")
            panel.wait_for_timeout(400)
            panel.evaluate("() => document.getElementById('m-pick').click()")
            panel.wait_for_timeout(700)
        if panel.locator('#m-pick').get_attribute('aria-pressed') == 'true':
            return
    raise SystemExit('could not arm Pick')


def dump(label, s):
    print(f'\n   --- {label} ---')
    print(f'   #branchName        = {s["branch"]!r} (picked={s["branchPicked"]})')
    print(f'   #chBranch expanded = {s["chExpanded"]}')
    print(f'   chip title         = {s["warnText"]!r} (off={s["branchOff"]})')
    print(f'   sheet rows         = {[r["name"] for r in s["rows"]]}')
    print(f'   sheet messages     = {s["msgs"]}')
    print(
        f'   sheet dialog       = role={s["dialogRole"]} modal={s["dialogModal"]} label={s["dialogLabel"]!r}'
    )
    print(f'   filter / focus     = {s["filterValue"]!r} / #{s["focusId"]}')
    print(f'   #status            = {s["status"]!r}')


def launch(pw):
    """The persistent context every script in this directory opens the same way.

    Its own profile dir, so a run never inherits the extension state of the last one — the
    token lives in `chrome.storage.session` and a shared profile would make "signs itself in"
    pass on a session somebody else opened.
    """
    return pw.chromium.launch_persistent_context(
        '/tmp/varic-branch-pick-e2e',
        headless=False,
        args=[
            f'--disable-extensions-except={EXT}',
            f'--load-extension={EXT}',
            '--no-first-run',
            '--no-default-browser-check',
        ],
    )


def sign_in(ctx, panel, sw, app):
    """Sign the panel in THROUGH ITS OWN BUTTON, and return whether a token landed.

    Nothing is pasted and nothing is seeded: the point of driving `#authBtn` is that the whole
    round trip — connect page, mint, postMessage, storage write — is what gets exercised. The
    session is cleared first so a token left by an earlier run cannot make this pass vacuously.
    """
    boot = ctx.new_page()
    boot.goto(f'{app}/extension/connect', wait_until='networkidle')
    boot.wait_for_timeout(1500)
    if '/login' in boot.url:
        boot.fill('input[type=email]', 'd@x.com')
        boot.fill('input[type=password]', 'pw12345!')
        boot.click('button:has-text("Sign in")')
        boot.wait_for_timeout(6000)
    boot.close()
    sw.evaluate(
        "async () => chrome.storage.session.remove(['varic_extension_token','varic_account'])"
    )
    # RELOAD BEFORE PRESSING, AND CHECK THE LABEL — the clear above happens BEHIND the panel's
    # back, straight into `chrome.storage.session`, so nothing tells the open document about it.
    # `#authBtn` is one control with two jobs: it reads "Sign in" signed out and the ACCOUNT
    # ("d@x.com") signed in, where it signs you out. Without the reload the press landed on the
    # signed-in spelling and SIGNED THE PANEL OUT — every downstream check then 401'd, and the
    # only visible symptom was `#status` reading "Signed out. Your marks are still here.", which
    # reads like a product failure rather than the harness pressing the wrong button.
    panel.reload()
    panel.wait_for_timeout(1200)
    label = panel.evaluate("() => document.getElementById('authBtn')?.innerText.trim()")
    if label != 'Sign in':
        # Loudly, not as a 40-iteration timeout: a control that is not the sign-in control
        # cannot sign anything in, and every assertion after this depends on it.
        raise SystemExit(f'sign_in: #authBtn reads {label!r}, not "Sign in" — refusing to press it')
    panel.click('#authBtn')
    for _ in range(40):
        panel.wait_for_timeout(500)
        got = sw.evaluate("""async () => {
            const g = await chrome.storage.session.get(['varic_extension_token','varic_account'])
            return {has: typeof g.varic_extension_token === 'string' && g.varic_extension_token.length > 0}
        }""")
        if got.get('has'):
            return got
    return {}
