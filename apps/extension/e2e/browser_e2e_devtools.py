"""The DevTools-capture journey, lifted out of browser_e2e.py at the 500-line ceiling.

IT IS ONE JOURNEY AND IT IS THE LONGEST ONE IN THAT SCRIPT: take a baseline, edit a rule the
way the Styles pane does, capture, edit again, capture again, and check that the second diff is
still measured from the ORIGINAL. Everything else in `browser_e2e.py` is the marking loop.

It is a helper rather than a suite of its own on purpose. It needs a signed-in panel with the
overlay armed on the fixture site, and it ends by leaving marks in the draft that the caller's
Build press then sends — splitting it into a tenth `*_e2e.py` would mean duplicating that whole
setup and would take the DevTools checks out of the one script that already drives it.

`check` is passed in rather than imported: every script in this directory hand-rolls its own,
and unifying the ten of them is a separate change.
"""

import json
import re


def run(panel, site, sw, check):
    """Drive the mode row's DevTools control end to end. Returns `page_recording`, so
    the caller can ask the page whether its baseline survived a build (L6)."""
    # The fixture must be the ACTIVE tab, because that is the tab the panel drives and the one
    # `page_recording` asks. Playwright's panel.evaluate does not steal focus, so this holds.
    site.bring_to_front()

    # ---- DEVTOOLS CAPTURE, THROUGH THE ONE BUTTON THAT DRIVES IT ----
    # The fixture's own rule, read from the page rather than hardcoded: every assertion
    # below is about this value surviving as the "from" side of the diff, and a hardcoded
    # copy of it is how the old '21px' check quietly stopped meaning anything.
    ORIGINAL = site.evaluate("""() => {
        for (const sheet of document.styleSheets)
            for (const rule of sheet.cssRules)
                if (rule.selectorText === '.plan') return rule.style.paddingTop
        return ''
    }""")
    check('the fixture has a .plan rule to edit', ORIGINAL != '', f'padding-top={ORIGINAL!r}')

    def edit_plan(padding):
        """Exactly what editing a value in the Styles pane does to the CSSOM."""
        return site.evaluate(
            """(p) => {
            for (const sheet of document.styleSheets)
                for (const rule of sheet.cssRules)
                    if (rule.selectorText === '.plan') { rule.style.padding = p; return true }
            return false
        }""",
            padding,
        )

    def page_recording():
        """What the PAGE says, not what the panel remembers. The recording lives there.

        RESOLVED THE WAY THE PANEL RESOLVES IT — the ACTIVE tab, not a URL match. `tabs.query`
        withholds `url` for any tab the extension has no host permission for, and the fixture
        site is exactly that: the manifest claims only 8002 and 5175, and reaches the fixture
        through `activeTab` + `scripting`. Matching on `x.url` therefore matched nothing and
        threw on `t.id`. The probe this replaced had the same bug and was only ever `print`ed,
        so it failed silently for as long as it existed.
        """
        return sw.evaluate(
            """async () => {
            const [t] = await chrome.tabs.query({active: true, currentWindow: true})
            if (!t) return {err: 'no active tab'}
            try { return await chrome.tabs.sendMessage(t.id, {kind:'devtools-state'}) }
            catch(e) { return {err:String(e)} }
        }"""
        )

    # NOTHING HAS TAKEN A BASELINE YET, and that is the single biggest thing this change
    # bought. The panel has been open, signed in and driving the overlay for the whole
    # script; under the old card it would have swept this page's CSS at panel-open time.
    before = page_recording()
    check(
        'no baseline is taken until the designer asks for one',
        before.get('recording') is False,
        json.dumps(before),
    )

    # PRESS ONE: take the baseline.
    panel.evaluate("() => document.getElementById('m-dev').click()")
    panel.wait_for_timeout(1800)
    started = panel.locator('#status').inner_text()
    check(
        'pressing DevTools takes a baseline and says where to go next',
        'Failed' not in started and 'Styles pane' in started,
        f'{started!r}',
    )
    held = page_recording()
    check('the page is now holding a baseline', held.get('recording') is True, json.dumps(held))
    check(
        'the button flips to Capture and lights up',
        panel.locator('#m-dev').inner_text().strip() == 'Capture'
        and panel.locator('#m-dev').get_attribute('aria-pressed') == 'true',
        panel.locator('#m-dev').inner_text(),
    )
    # AND IT IS NOT EXCLUSIVE WITH THE PICKER. Pick was armed before this press and must
    # still be armed after it: this control never takes the pointer.
    check(
        'arming capture does not disarm the picker',
        panel.locator('#m-pick').get_attribute('aria-pressed') == 'true',
    )

    # PRESS TWO: a real DevTools rule edit, captured.
    edit_plan('28px 22px')
    site.wait_for_timeout(400)
    panel.evaluate("() => document.getElementById('m-dev').click()")
    panel.wait_for_timeout(2500)
    captured = panel.locator('#status').inner_text()
    # WHAT THIS USED TO ASSERT: "'21px' in captured or 'change' in captured.lower()". The
    # first arm was dead — the status line has never carried a CSS value — and the second
    # is true of every capture verdict there is, including "Nothing changed." and "We could
    # not read this page's CSS at all". It could not fail. What a capture owes the designer
    # is the count and the supersede rule, and both are in the verdict now.
    check(
        'the capture verdict reaches the designer, with a count',
        re.search(r'Captured \d+ changes?\.', captured) is not None
        and 'replaces, never stacks' in captured,
        f'{captured!r}',
    )
    print('  capture said:', captured)

    def plan_row():
        """The .plan row's from -> to line, as the panel draws it."""
        rows = panel.locator('.listwrap .item')
        for i in range(rows.count()):
            text = rows.nth(i).inner_text()
            if 'plan' in text:
                return ' '.join(text.split())
        return ''

    panel.wait_for_timeout(800)
    row = plan_row()
    # THE ACTUAL EDIT, IN THE LIST. `21px -> 28px`, both sides, on the rule that was edited.
    check(
        'the change list shows the real edit, from the original value',
        ORIGINAL in row and '28px' in row,
        f'{row!r}',
    )

    # PRESS THREE — THIS IS THE REGRESSION THE WHOLE CHANGE HANGS ON (L5).
    # A press while a baseline is held is a CAPTURE, never a re-baseline. `start()` did
    # `session = recording` unconditionally until 2026-08-26; under the card that was only
    # reachable after Discard, and under a mode-row button it is one press away. A silent
    # re-baseline turns one decision into `21 -> 28`, `28 -> 33` — two commits that partly
    # undo each other. So: edit again, capture again, and the row must still name the
    # ORIGINAL as its "from".
    edit_plan('33px 27px')
    site.wait_for_timeout(400)
    panel.evaluate("() => document.getElementById('m-dev').click()")
    panel.wait_for_timeout(2500)
    again = plan_row()
    check(
        'a second capture still diffs against the ORIGINAL baseline, not the last capture',
        ORIGINAL in again and '33px' in again and '28px' not in again,
        f'{again!r}',
    )
    check(
        'and it superseded rather than stacked — one row for one rule',
        sum(
            1
            for i in range(panel.locator('.listwrap .item').count())
            if 'plan' in panel.locator('.listwrap .item').nth(i).inner_text()
        )
        == 1,
    )
    # The control never offers a way off: three presses in, it still says Capture.
    check(
        'there is no disarm gesture — the label never becomes an off switch',
        panel.locator('#m-dev').inner_text().strip() == 'Capture',
        panel.locator('#m-dev').inner_text(),
    )

    return page_recording
