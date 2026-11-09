"""Choosing a branch for one build — read off the RENDERED PANEL and the REAL PACKET.

WHY THIS EXISTS, and it is site_state_e2e.py's reason one step further along. That file was
written because `Project not connected` was provably in `dist/panel/panel.js` while the
screen showed something else: grepping a bundle answers whether a string COMPILED,
not whether it RENDERS. This feature has a second half that a bundle grep is even worse at —
the value the designer reads and the value the packet carries have to be the SAME value, and
the whole class of bug this replaces (`extension_resolve.branch_for` reading a placeholder as
the designer's answer) is exactly the two disagreeing.

So every check here reads one of two live things:

  * the rendered panel document (`#dest`, `#branchName`, `.bp-warn`, and the modal sheet in
    `#sheet` — which is where the list moved on 2026-08-26, out of the `aria-live` card)
  * the DRAFT THE CONTENT SCRIPT PERSISTED, straight out of `chrome.storage.session` in the
    service worker. `toPacket` ships `draft.site` verbatim, so the stored `site.branch` and
    `site.branch_source` ARE what the build would be submitted with. Nothing here trusts a
    panel string as evidence about the wire.

The branch list is the live API's, not a stub: check 3 fetches
`/api/devtools/extension/branches/` with the token the panel minted and asserts the panel's
rows match it name for name. If the repo has only one branch, that is reported and the
off-default checks are SKIPPED rather than faked.

THE FILTER IS NOT CLIENT-SIDE ANY MORE, which changes what 6b may assert. What is typed goes to
the SERVER as well (`?q=`, debounced by `branchAction.FILTER_MS`), because the page caps at 300
and a real repo has thousands — and the server searches every branch for the same SUBSTRING the
local filter looks for, so once the reply lands the rows are the server's answer and the local
hits were only a preview of it. 6b asks the live API rather than assuming the old `api_branches`
order, which flipped the moment one branch name contained another. The search's own states — the
round trip itself, an exact zero, and a search that fails without taking the list with it — are
one file over, in `branch_search_e2e.py`; this file stays the PICK journey.

PREREQUISITES (the harness's standing ones):
    cd apps/extension/e2e/fixture-site && python3 -m http.server 8899 &
    the local stack on 8002/5175, with http://localhost:8899 claimed by a project
    VARIC_API_BASE=http://localhost:8002 VARIC_APP_BASE=http://localhost:5175 \
      npm run build --prefix apps/extension

The panel is opened as a TAB and the SITE tab is kept active — the whole harness's idiom, and
the reason `settle()` nudges with `draft-changed`. Playwright cannot drive Chrome's docked
frame; the document is the same one.
"""

import json
import sys

from branch_pick_probe import (
    PROBE,
    arm_pick,
    await_rows,
    boot,
    brief,
    clear_filter,
    dump,
    launch,
    live_branches,
    live_site,
    mark,
    marking_screen,
    settle,
    stored_site,
    type_filter,
)
from playwright.sync_api import sync_playwright

CLAIMED = 'http://localhost:8899/'
# The claim is stored without the trailing slash, and `resolve_origin` matches it exactly.
ORIGIN = CLAIMED.rstrip('/')
API = 'http://localhost:8002'
APP = 'http://localhost:5175'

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
        sw, site, site_tab, panel = up['sw'], up['site'], up['tab'], up['panel']
        # FAILS FIRST AND LOUDLY, for site_state_e2e.py's reason: if Chrome is running some
        # other copy of dist/, every check below is measuring the wrong artifact.
        check(
            'the panel under test is THIS build — the chip says LOCAL',
            'LOCAL' in (up['first']['ver'] or ''),
            f'#ver rendered {up["first"]["ver"]!r}; expected "v0.1.0 · LOCAL"',
        )
        check(
            'the panel signs itself in — nothing pasted, no token seeded',
            up['token'].get('has') is True,
            f'{up["token"]} — nothing below can mean anything without a real token',
        )

        # ---- 1. THE CARD, BEFORE ANYBODY CHOOSES -------------------------------------
        s = marking_screen(panel, site, sw, CLAIMED)
        dump('CONNECTED, NOTHING CHOSEN', s)
        # WHICH REPO IS ASKED, NOT ASSUMED — see `live_site`. A module constant made this a
        # claim about one person's fixture rather than about the panel.
        site_live = live_site(sw, API, ORIGIN)
        repo = (site_live['body'] or {}).get('github_repo') or ''
        check(
            f'the destination card names the repo the API resolved ({repo or "<none>"})',
            repo != '' and repo in (s['destText'] or ''),
            f'#dest rendered {(s["destText"] or "")[:200]!r}; /extension/site/ '
            f'-> {site_live["status"]} repo={repo!r}',
        )
        check(
            'and it names a branch, which is the project default',
            (s['branch'] or '') not in ('', None),
            f'#branchName rendered {s["branch"]!r}',
        )
        check(
            'nothing is flagged as off-default, because nothing was chosen',
            s['branchOff'] is False and 'Not the default' not in (s['warnText'] or ''),
            f'off={s["branchOff"]} title={s["warnText"]!r}',
        )
        default_branch = (s['branch'] or '').strip()

        # ---- 2. WHAT THE LIVE API ACTUALLY HAS ---------------------------------------
        # The panel's rows are checked AGAINST this, so a picker that renders a hard-coded
        # list, or the previous site's list, cannot pass.
        live = live_branches(sw, API, ORIGIN)
        print(f'\n   GET /extension/branches/ -> {live["status"]} {json.dumps(live["body"])[:400]}')
        check(
            'the live API answers the branches endpoint',
            live['status'] == 200,
            f'{live["status"]} {json.dumps(live["body"])[:300]} — the endpoint is the '
            'backend half of this feature; every check below needs it',
        )
        api_branches = (live['body'] or {}).get('branches') or []
        api_default = (live['body'] or {}).get('default_branch') or ''

        # ---- 3. THE PICKER OPENS, ON THE LIVE LIST -----------------------------------
        panel.evaluate("() => document.getElementById('chBranch').click()")
        panel.wait_for_timeout(2500)
        o = panel.evaluate(PROBE)
        dump('PICKER OPEN', o)
        check(
            'pressing change opens the picker',
            o['pickOpen'] is True and o['chExpanded'] == 'true',
            f'pickOpen={o["pickOpen"]} aria-expanded={o["chExpanded"]}',
        )
        # THE A11Y HALF, and it is why this is a sheet rather than a wider inline list. The list
        # used to render inside #dest, which is aria-live="polite": pressing `change` announced
        # every branch and left focus on the button. A dialog is not a live region, and
        # `destRows` is what stops the list creeping back into one.
        check(
            'and it is a real labelled dialog, with no list left in the aria-live card',
            o['dialogRole'] == 'dialog'
            and o['dialogModal'] == 'true'
            and o['dialogLabel'] == 'Pick a branch for this build'
            and o['destRows'] == 0,
            f'role={o["dialogRole"]} aria-modal={o["dialogModal"]} label={o["dialogLabel"]!r} '
            f'rows still inside #dest = {o["destRows"]}',
        )
        # THE ONE THING THE SHEET BUYS OVER THE LIST IT REPLACES. A repo can have hundreds of
        # branches; Focus is on the filter or the feature is a scroller again.
        check(
            'the filter has focus the moment it opens — no click needed to search',
            o['focusId'] == 'bsFilter',
            f'document.activeElement was #{o["focusId"]}, expected #bsFilter',
        )
        names = [r['name'] for r in o['rows']]
        check(
            'and it lists the branches the LIVE API named, in order',
            names == api_branches,
            f'panel showed {names}; the API returned {brief(api_branches)}',
        )
        check(
            'the rows are real controls — enabled, with area',
            len(o['rows']) > 0 and all(r['w'] > 0 and r['h'] > 0 for r in o['rows']),
            f'{[(r["name"], r["w"], r["h"]) for r in o["rows"]]}',
        )
        check(
            'the project default is marked as such',
            any(r['tag'] == 'default' and r['name'] == api_default for r in o['rows']),
            f'default={api_default!r}; tags={[(r["name"], r["tag"]) for r in o["rows"]]}',
        )
        check(
            'nothing claims to be chosen yet',
            all(r['current'] is None for r in o['rows']),
            f'{[(r["name"], r["current"]) for r in o["rows"]]}',
        )

        # ---- 4. CHOOSING ONE ---------------------------------------------------------
        others = [n for n in api_branches if n != api_default]
        target = others[0] if others else api_default
        one_branch = not others
        if one_branch:
            skipped(
                'the off-default warning is on screen',
                f'{repo} has exactly one branch ({brief(api_branches)}) — there is no non-default '
                'branch to pick, so the state that produces a surprising PR is unreachable '
                'against this repo. Pushing a second branch to it would make this real.',
            )
        panel.evaluate(
            '(act) => document.querySelector(`[data-site-act="${act}"]`).click()',
            f'branch:{target}',
        )
        panel.wait_for_timeout(2500)
        c = settle(panel, site, sw, 2200)
        dump(f'CHOSEN: {target}', c)
        check(
            'the chosen branch is what the card now names',
            (c['branch'] or '').strip() == target,
            f'#branchName rendered {c["branch"]!r}, chose {target!r}',
        )
        check(
            'the picker shut once the question was answered',
            c['pickOpen'] is False and c['chExpanded'] == 'false',
            f'pickOpen={c["pickOpen"]} aria-expanded={c["chExpanded"]}',
        )
        check(
            'the status line says what the press did',
            target in (c['status'] or ''),
            f'#status rendered {c["status"]!r}',
        )
        if not one_branch:
            check(
                'the off-default callout is on the chip, naming the default',
                c['branchOff'] is True and api_default in (c['warnText'] or ''),
                f'off={c["branchOff"]} title={c["warnText"]!r}',
            )
            check(
                'and the branch chip is visibly not the ordinary one',
                c['branchPicked'] is True,
                f'#branchName class picked={c["branchPicked"]}',
            )

        # ---- 5. THE PACKET. This is the check the whole feature exists for. ----------
        # A draft opened AFTER the choice: `site()` seeds it from what the page is holding.
        arm_pick(panel)
        mark(site, 'cta-team', 'Make this button bigger')
        panel.wait_for_timeout(1200)
        stored = stored_site(sw, site_tab)
        print(f'\n   PERSISTED DRAFT site = {json.dumps(stored)}')
        check(
            'a draft opened AFTER the choice carries it into the packet',
            (stored or {}).get('site', {}).get('branch') == target,
            f'stored site = {json.dumps(stored)}',
        )
        # THE PAIRING IS THE CONTRACT. `extension_resolve.branch_for` reads `site.branch` ONLY
        # when the source says a human chose it — a name sent with `default` is a placeholder
        # the backend ignores, and that mismatch is what resolved a designer's marks against a
        # second clone of `main`.
        check(
            'and says a HUMAN chose it, which is the only reason the backend will read it',
            (stored or {}).get('site', {}).get('branch_source') == 'user_selected',
            f'branch_source = {(stored or {}).get("site", {}).get("branch_source")!r}; '
            'anything but user_selected or remembered_per_domain is ignored by branch_for',
        )

        # ---- 6. CHOOSING WITH A DRAFT ALREADY OPEN -----------------------------------
        # The harder half: the draft's site pointer was stamped before the press, so it has to
        # be rewritten or the packet ships the branch the designer replaced.
        second = others[1] if len(others) > 1 else api_default
        panel.evaluate("() => document.getElementById('chBranch').click()")
        # THE BUG THIS ASSERTION EXISTS FOR. Re-opening used to flip a boolean and draw nothing:
        # every unit test passed because they asked the module for its state instead of asking
        # whether anything was PAINTED. This is the press a designer makes when they change
        # their mind, so what matters is that rows end up on screen.
        #
        # NOT "with no second fetch" — it re-asks by design (`branchAction.act` drops the cached
        # list so a branch cut a minute ago is visible), which is why this waits for rows rather
        # than sleeping 1500ms. Three live GitHub pages routinely outlast that, and the flat wait
        # made a correct panel look empty.
        reopened = await_rows(panel, want=len(api_branches))
        check(
            'the picker opens again and repaints the list, re-fetching as it goes',
            reopened['pickOpen'] is True and len(reopened['rows']) == len(api_branches),
            f'pickOpen={reopened["pickOpen"]} rows={len(reopened["rows"])} '
            f'(expected {len(api_branches)})',
        )
        # ---- 6b. THE FILTER, which is the reason this is a sheet ---------------------
        # ONE QUESTION, ANSWERED TWICE. What is typed goes to the SERVER (`?q=`, debounced) as
        # well as to the local filter over the page already fetched, because the page caps at
        # 300 and a real repo has thousands — and both look for the same SUBSTRING. So once the
        # reply lands the rows ARE the server's answer (`branchNotice.sheetRows` draws it and
        # drops the preview), and on a repo this size that answer must equal what the local
        # filter found. Their agreeing is itself the v2 claim: the same question, twice.
        remote = live_branches(sw, API, ORIGIN, second)
        hits = (remote['body'] or {}).get('branches') or [] if remote['status'] == 200 else []
        matching = [b for b in api_branches if second.lower() in b.lower()]
        type_filter(panel, second)
        f = panel.evaluate(PROBE)
        dump(f'FILTERED: {second!r}', f)
        check(
            "typing in the filter draws the server's own answer for what was typed",
            [r['name'] for r in f['rows']] == hits and f['filterValue'] == second,
            f'filter={f["filterValue"]!r} showed {brief([r["name"] for r in f["rows"]])}; '
            f'?q={second!r} answered {brief(hits)} ({remote["status"]})',
        )
        check(
            'and that answer is the same question the local filter asks, not a second one',
            hits == matching,
            f'?q={second!r} answered {brief(hits)} while the loaded page {brief(api_branches)} contains '
            f'{brief(matching)} — on a repo inside the page cap these cannot legitimately differ',
        )
        check(
            'and it is a narrowing — the whole list is not still on screen',
            len(hits) < len(api_branches),
            f'{second!r} draws {len(hits)} of {len(api_branches)} branches, so this '
            'check cannot tell a filter from a no-op against this repo',
        )
        check(
            'the top match is armed for Enter, so the keyboard alone can choose',
            f['activeRow'] is not None
            and (f['rows'][0]['selected'] if f['rows'] else None) == 'true',
            f'aria-activedescendant={f["activeRow"]!r}; '
            f'selected={[(r["name"], r["selected"]) for r in f["rows"]]}',
        )
        clear_filter(panel)
        b = panel.evaluate(PROBE)
        check(
            'clearing the filter brings the whole list back',
            [r['name'] for r in b['rows']] == api_branches and b['filterValue'] == '',
            f'filter={b["filterValue"]!r} showed {brief([r["name"] for r in b["rows"]])}',
        )

        # CHOSEN WITHOUT THE MOUSE where the repo allows it: filter to the branch, press Enter.
        # This is a control a designer uses mid-flow and it must not need a pointer.
        # The TOP ROW is what Enter presses, and the server's answer decides which that is.
        by_key = hits and hits[0] == second
        if by_key:
            type_filter(panel, second)
            panel.keyboard.press('Enter')
        else:
            skipped(
                'the keyboard alone chooses a branch',
                f'{second!r} is not the top row for its own filter ({brief(hits)}), so Enter '
                'would choose a different branch — clicked instead rather than faking it.',
            )
            panel.evaluate(
                '(act) => document.querySelector(`[data-site-act="${act}"]`).click()',
                f'branch:{second}',
            )
        panel.wait_for_timeout(2000)
        if by_key:
            k = panel.evaluate(PROBE)
            check(
                'the keyboard alone chooses a branch — filter, Enter, done',
                (k['branch'] or '').strip() == second and k['pickOpen'] is False,
                f'#branchName rendered {k["branch"]!r} and pickOpen={k["pickOpen"]} '
                f'after typing {second!r} and pressing Enter',
            )
        after = stored_site(sw, site_tab)
        print(f'\n   PERSISTED DRAFT site (after re-choosing) = {json.dumps(after)}')
        check(
            'changing the branch with marks already down rewrites the OPEN draft',
            (after or {}).get('site', {}).get('branch') == second
            and (after or {}).get('entries', 0) >= 1,
            f'stored site = {json.dumps(after)}; expected branch {second!r} with the mark kept',
        )
        check(
            'and the packet still says a human chose it',
            (after or {}).get('site', {}).get('branch_source') == 'user_selected',
            f'{json.dumps(after)}',
        )

        # ---- 6c. THE THIRD EMPTY STATE, AND THE WAY OUT ------------------------------
        # A filter that matches nothing must not read as either of the other two empty states:
        # an empty repo is a claim about the repository and a failed fetch is a claim about us.
        panel.evaluate("() => document.getElementById('chBranch').click()")
        panel.wait_for_timeout(1500)
        type_filter(panel, 'zzq-no-such-branch')
        n = panel.evaluate(PROBE)
        dump('FILTERED TO NOTHING', n)
        msgs = ' '.join(n['msgs'])
        check(
            'a filter that matches nothing says so — never "this repo has no branches"',
            len(n['rows']) == 0
            and 'No branch matches' in msgs
            and 'saw no branches' not in msgs
            and "Couldn't read" not in msgs,
            f'rows={len(n["rows"])} messages={n["msgs"]}',
        )
        # AND IT SAYS NOTHING ELSE. The count that used to ride this sentence ("this repo has
        # N") was the LOADED page's length wearing a repo total's clothes — reachable only
        # because nothing on the wire could tell a capped page from a whole repo. `total` is
        # exact now, and an exact zero has nothing left to qualify: no count, and no cap.
        check(
            'and does not qualify it with a number it could once only guess at',
            'this repo has' not in msgs and str(len(api_branches)) not in msgs,
            f'messages={n["msgs"]}; the repo has {len(api_branches)} branches, and a zero '
            'match count for the WHOLE repo is not a fact about that number',
        )
        panel.keyboard.press('Escape')
        panel.wait_for_timeout(1200)
        e = panel.evaluate(PROBE)
        check(
            'Escape closes the sheet',
            e['pickOpen'] is False and e['chExpanded'] == 'false',
            f'pickOpen={e["pickOpen"]} aria-expanded={e["chExpanded"]}',
        )
        # THE FLAGGED A11Y GAP. Focus was never moved into the old picker and never came back
        # from it; a modal that dumps focus on <body> is a modal you have to reach for a mouse
        # to escape from.
        check(
            'and focus comes back to the change button, not to nowhere',
            e['focusId'] == 'chBranch',
            f'document.activeElement was #{e["focusId"]}, expected #chBranch',
        )
        check(
            'closing without choosing changes nothing about where the build goes',
            (e['branch'] or '').strip() == second,
            f'#branchName rendered {e["branch"]!r}, expected {second!r} — Escape is not a choice',
        )

        # A CLICK OUTSIDE IS THE OTHER WAY OUT, and it is a REAL mouse event on the scrim —
        # a synthetic .click() would prove only that a handler exists, not that anything on
        # screen is reachable by a pointer at that point.
        panel.evaluate("() => document.getElementById('chBranch').click()")
        panel.wait_for_timeout(1500)
        box = panel.evaluate('() => ({w: window.innerWidth, h: window.innerHeight})')
        panel.mouse.click(box['w'] / 2, 30)
        panel.wait_for_timeout(1200)
        x = panel.evaluate(PROBE)
        check(
            'clicking outside the sheet closes it, and hands focus back too',
            x['pickOpen'] is False and x['chExpanded'] == 'false' and x['focusId'] == 'chBranch',
            f'pickOpen={x["pickOpen"]} aria-expanded={x["chExpanded"]} focus=#{x["focusId"]}',
        )
        check(
            'and that is not a choice either — the branch is untouched',
            (x['branch'] or '').strip() == second,
            f'#branchName rendered {x["branch"]!r}, expected {second!r}',
        )

        # ---- 7. THE ORIGIN THE CHOICE MAY NOT LEAVE ---------------------------------
        # A branch picked for staging must never ride a build made on prod. The choice lives in
        # the document, so a navigation is what has to end it — driven here rather than argued.
        site.goto('http://localhost:8899/demo.html', wait_until='domcontentloaded')
        site.wait_for_timeout(1200)
        same = settle(panel, site, sw, 2600)
        check(
            'moving around INSIDE the site keeps the choice — same origin, same build',
            (same['branch'] or '').strip() == second,
            f'#branchName rendered {same["branch"]!r} after a same-origin navigation',
        )
        site.goto('http://example.com/', wait_until='domcontentloaded')
        site.wait_for_timeout(1500)
        site.goto(CLAIMED, wait_until='domcontentloaded')
        site.wait_for_timeout(1200)
        back = settle(panel, site, sw, 3200)
        dump('BACK, AFTER LEAVING THE ORIGIN', back)
        check(
            'leaving the origin and coming back resets to the project default',
            # `warnText` is the chip's title, which is now always present — it says "the
            # project default" when nothing is chosen. The reset invariant is that the chip
            # is no longer flagged `off` and no longer flagged `picked`: the choice is gone,
            # not merely pointing at the default by coincidence.
            (back['branch'] or '').strip() == default_branch
            and back['branchOff'] is False
            and back['branchPicked'] is False
            and 'Not the default' not in (back['warnText'] or ''),
            f'#branchName rendered {back["branch"]!r} (picked={back["branchPicked"]} '
            f'off={back["branchOff"]}), expected the default {default_branch!r}, unchosen',
        )
    finally:
        ctx.close()

print(f'\n{len(ok)} passed, {len(fail)} failed, {len(skip)} skipped')
if skip:
    print('SKIPPED: ' + ', '.join(skip))
if fail:
    print('FAILED: ' + ', '.join(fail))
    sys.exit(1)
