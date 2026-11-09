"""Finding a branch in a repo too big to list — the WHOLE-REPO search, in a real Chrome.

WHY A SECOND SUITE rather than more of branch_pick_e2e.py: that file is the PICK journey (open
the sheet, choose, prove the packet carries it, prove the choice cannot leave its origin) and
sits at 457 of the 500-line ceiling `infra/scripts/check_file_size.py` enforces. This one is the
SEARCH — what happens when the branch is not in the page the picker loaded. Same probe, same
boot, same `#sheet`; a different question, and one a designer only ever asks on a big repo.

WHY IT IS HERE AT ALL. `apps/extension/vitest.config.ts` runs the `node` environment with no
renderer, so `branchSheet.ts` — the DOM wiring that turns a debounced reply into rows, and the
keyboard cursor that reads them — is reachable from no unit test in this package. The copy and
the cursor decision live out in `branchNotice.ts` where tests can reach them; everything that
puts them on screen is covered by this script and by nothing else.

WHAT IT CAN AND CANNOT PROVE AGAINST A SMALL REPO, said out loud, because the difference is the
whole value of the feature. The server searches every branch for the typed SUBSTRING — the same
question the local filter asks of the page it holds — so on a repo whose branches all fit inside
the 300 the picker loads, the two answers are IDENTICAL and no row and no sentence can be
attributed to the server by its content. (v1 could: its server answered a PREFIX question, so
"No branch starts with X — these contain it." was unforgeable locally. That sentence is deleted,
because the split brain it described is.)

TWO WITNESSES SURVIVE EVEN ON A SMALL REPO. The `Searching all branches for X…` note is set
SYNCHRONOUSLY on the keystroke and can only be CLEARED by a reply landing, so present-then-gone
with the same text still in the box is a round trip that happened. And breaking the bearer makes
the SEARCH fail while the list stays whole — a screen the local filter cannot produce at all.

AND ON A BIG ENOUGH REPO, THE REAL ONE. §2b asks the live API which substrings reach past the
loaded page, then asserts that a branch the page NEVER HELD is drawn as a pressable row and that
the local filter could not have produced it. That is the only assertion here whose passing
requires the server to have been asked, and it is the state the whole feature exists for — such
a branch was previously unreachable, with no free-text entry and no filter that could see it, so
Build silently went to the project default. Verified 2026-09-02 against a 346-branch repo whose
picker loads 300: `q='release'` drew `release/0.1.66-bump` and three siblings, none of them in
the page. It SKIPS, naming the repo size that would make it real, only when every branch already
fits inside the page — never faked.

PREREQUISITES (branch_pick_e2e.py's, verbatim):
    cd apps/extension/e2e/fixture-site && python3 -m http.server 8899 &
    the local stack on 8002/5175, with http://localhost:8899 claimed by a project
    VARIC_API_BASE=http://localhost:8002 VARIC_APP_BASE=http://localhost:5175 \
      npm run build --prefix apps/extension
"""

import json
import sys

from branch_pick_probe import (
    PROBE,
    SEARCH_MS,
    SHEET_STATE,
    boot,
    brief,
    broken_token,
    clear_filter,
    dump,
    launch,
    live_branches,
    marking_screen,
    type_filter,
)
from playwright.sync_api import sync_playwright

CLAIMED = 'http://localhost:8899/'
ORIGIN = CLAIMED.rstrip('/')
API = 'http://localhost:8002'
APP = 'http://localhost:5175'
# `repo_branches.MAX_BRANCHES` — the page the picker loads. A repo under this cannot exercise
# the state the whole feature exists for, which is why one check below is a SKIP and not a pass.
PAGE_CAP = 300

ok, fail, skip = [], [], []


def check(n, c, d=''):
    (ok if c else fail).append(n)
    print(('  PASS  ' if c else '  FAIL  ') + n + (f'\n          {d}' if d else ''))


def skipped(n, why):
    skip.append(n)
    print(f'  SKIP  {n}\n          {why}')


with sync_playwright() as pw:
    ctx = launch(pw)
    try:
        # ---- 0. THE BUILD UNDER TEST, AND A SIGNED-IN PANEL --------------------------
        up = boot(ctx, CLAIMED, APP)
        sw, site, panel = up['sw'], up['site'], up['panel']
        check(
            'the panel under test is THIS build, signed in through its own button',
            'LOCAL' in (up['first']['ver'] or '') and up['token'].get('has') is True,
            f'#ver rendered {up["first"]["ver"]!r}, sign-in returned {up["token"]} — if Chrome '
            'is running some other copy of dist/, nothing below measures this change',
        )
        marking_screen(panel, site, sw, CLAIMED)

        # ---- 1. WHAT THE LIVE API HAS, WHICH IS WHAT THE SEARCH NARROWS --------------
        live = live_branches(sw, API, ORIGIN)
        print(f'\n   GET /extension/branches/ -> {live["status"]} {json.dumps(live["body"])[:300]}')
        check(
            'the live API answers the branches endpoint',
            live['status'] == 200,
            f'{live["status"]} {json.dumps(live["body"])[:300]} — every check below needs it',
        )
        api_branches = (live['body'] or {}).get('branches') or []
        api_default = (live['body'] or {}).get('default_branch') or ''

        panel.evaluate("() => document.getElementById('chBranch').click()")
        panel.wait_for_timeout(2500)
        o = panel.evaluate(PROBE)
        dump('PICKER OPEN', o)
        check(
            'the picker opens on the live list — the page the search reaches past',
            o['pickOpen'] is True and [r['name'] for r in o['rows']] == api_branches,
            f'pickOpen={o["pickOpen"]} rows={brief([r["name"] for r in o["rows"]])}; '
            f'the API returned {brief(api_branches)}',
        )

        # ---- 2. THE SERVER IS ACTUALLY ASKED, AND ITS ANSWER DRAWN -------------------
        # A 5000-branch repo loads its first 300, so the designer's branch is very likely not in
        # the page at all and no client-side filter can reach it — the picker then looked
        # complete while the build quietly went to the default. The fix is to ask the SERVER the
        # same substring question, over every branch there is.
        #
        # THE ROUND TRIP IS THE WITNESS, because on this repo the answer cannot be. The note is
        # rendered from `remote.kind === 'searching'`, which `onFilter` sets on the keystroke
        # itself and only a landed or failed reply replaces; nothing else on screen changes it
        # while the same text sits in the filter. So: type, see it, wait for it to go.
        stem = api_branches[0][:4] if api_branches else ''
        panel.keyboard.type(stem, delay=25)
        mid = panel.evaluate(SHEET_STATE)
        # NOT `dump` — that renders a full PROBE state, and this is the small SHEET_STATE
        # snapshot. Passing it through crashed on a missing key before any check ran.
        print(f'\n   --- ASKED: {stem!r} --- sheet={mid}')
        check(
            'typing puts the sheet into a state only a REPLY can leave',
            mid['searching'] is True,
            f'sheet={mid} — the note comes from `remote.searching`, set synchronously by '
            'branchAction.onFilter, so its absence here means no request was ever owed',
        )
        for _ in range(SEARCH_MS // 100):
            if not panel.evaluate(SHEET_STATE)['searching']:
                break
            panel.wait_for_timeout(100)
        u = panel.evaluate(PROBE)
        after = panel.evaluate(SHEET_STATE)
        dump(f'ANSWERED: {stem!r}', u)
        contains = [b for b in api_branches if stem.lower() in b.lower()]
        check(
            'and the reply lands, replacing the local preview with the whole-repo answer',
            after['searching'] is False and [r['name'] for r in u['rows']] == contains,
            f'sheet={after} rows={brief([r["name"] for r in u["rows"]])}; the live ?q={stem!r} matches '
            f'{contains} — a searching note that never cleared is a reply that never arrived, '
            'and this repo is small enough that the answer must equal the local one',
        )
        check(
            'and they are real controls, not a sentence with a list drawn under it',
            len(u['rows']) > 0 and all(r['w'] > 0 and r['h'] > 0 for r in u['rows']),
            f'{[(r["name"], r["w"], r["h"]) for r in u["rows"]]}',
        )
        # AND THE EXACT COUNT IS NOT GUESSED AT. `total` is GitHub's own count over the whole
        # repository, so a complete answer says NOTHING under the rows — no cap note, and above
        # all not the deleted "this repo has N", which named a loaded count as a repo total.
        said = ' '.join(u['msgs'])
        check(
            'a complete answer is silent — the list IS the answer',
            'Showing' not in said and 'this repo has' not in said and 'starts with' not in said,
            f'messages={u["msgs"]}; every match is on screen, so there is nothing to qualify',
        )
        # ---- 2b. THE WHOLE POINT: A BRANCH THE LOADED PAGE NEVER HAD -----------------
        # THE check. Everything above would still pass on a repo inside the page cap, where the
        # remote answer cannot be told from the local one by content. This is the one assertion
        # that can only pass because the SERVER was asked: a row whose name is provably not in
        # the 300 the picker loaded. Before this feature that branch was unreachable — no
        # free-text entry, no filter that could see it — and Build went to the default instead.
        #
        # DISCOVERED, NOT HARD-CODED. The harness asks the live API which substrings reach past
        # the page rather than naming a branch that will be deleted next month.
        loaded = set(api_branches)
        probe_q, outside = '', []
        for cand in ('release', 'release/0.1', 'refactor/', 'chore/', 'feat/', 'fix/'):
            ans = live_branches(sw, API, ORIGIN, cand)
            if ans['status'] != 200:
                continue
            names = (ans['body'] or {}).get('branches') or []
            gap = [n for n in names if n not in loaded]
            if gap:
                probe_q, outside = cand, gap
                break
        if probe_q == '':
            skipped(
                'a match OUTSIDE the loaded page is drawn as a pressable row',
                f'every branch this repo has is already inside the {len(api_branches)} the '
                f'picker loaded, so no row here could come from the remote leg alone. Needs a '
                f'repo with more than {PAGE_CAP} branches.',
            )
        else:
            clear_filter(panel)
            type_filter(panel, probe_q)
            g = panel.evaluate(PROBE)
            drawn = [r['name'] for r in g['rows']]
            reached = [n for n in outside if n in drawn]
            check(
                'a match OUTSIDE the loaded page is drawn as a pressable row',
                len(reached) > 0
                and all(r['w'] > 0 and r['h'] > 0 for r in g['rows'] if r['name'] in reached),
                f'q={probe_q!r} drew {brief(drawn)}; of the {len(outside)} matches the loaded '
                f'page never had ({brief(outside, 4)}), these reached the sheet: '
                f'{brief(reached, 4)}',
            )
            check(
                'and the local filter provably could not have produced it',
                len(reached) > 0 and not (set(reached) & loaded),
                f'{brief(reached, 4)} are absent from the {len(api_branches)}-branch page the '
                f'panel holds, so the only way onto the screen was the server',
            )
            clear_filter(panel)

        # ---- 3. A SEARCH THAT FAILS MUST NOT TAKE THE LIST WITH IT -------------------
        # The branches are on screen and every row is still pressable; what failed is the SEARCH.
        # "Couldn't read the branches" would be a claim about the list, and an error screen over
        # a picker that is working perfectly well is what sends a designer to GitHub in a tab.
        clear_filter(panel)
        with broken_token(sw):
            type_filter(panel, stem)
            g = panel.evaluate(PROBE)
        dump(f'SEARCH FAILED: {stem!r}', g)
        broke = ' '.join(g['msgs'])
        check(
            'a search that fails keeps the branches on screen and pressable',
            "Couldn't search all branches" in broke
            and "Couldn't read the branches" not in broke
            and 'saw no branches' not in broke
            and len(g['rows']) > 0
            and all(r['w'] > 0 and r['h'] > 0 for r in g['rows']),
            f'messages={g["msgs"]} rows={[(r["name"], r["w"]) for r in g["rows"]]} — a failed '
            'search may not replace a list that is sitting there working',
        )
        check(
            'and it still names where the build will land',
            'Build still opens against' in broke and api_default in broke,
            f'messages={g["msgs"]}; expected the destination named as {api_default!r} — a '
            'designer who cannot search has not lost anything yet, and should be told so',
        )
        # AND IT IS NOT STICKY. The token is back; the same keystrokes must now succeed, or the
        # failure state is one the designer can only leave by closing the panel.
        clear_filter(panel)
        type_filter(panel, stem)
        r = panel.evaluate(PROBE)
        check(
            'and the next search after the failure works',
            "Couldn't search all branches" not in ' '.join(r['msgs']) and len(r['rows']) > 0,
            f'messages={r["msgs"]} rows={[x["name"] for x in r["rows"]]}',
        )
    finally:
        ctx.close()

print(f'\n{len(ok)} passed, {len(fail)} failed, {len(skip)} skipped')
if skip:
    print('SKIPPED: ' + ', '.join(skip))
if fail:
    print('FAILED: ' + ', '.join(fail))
    sys.exit(1)
