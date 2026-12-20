"""Real-BROWSER gate for the harness settings pane (FB-20 / R110).

Boots the same real stack the R20-R23 gate uses — the backend's desktop profile serving
the BUILT web frontend same-origin — then drives headless Chromium against the WORKSPACE's
Settings → Harness (the default every project without its own runs with; a project's Settings
no longer has a Harness section) and asserts the two claims the redesign makes:

  1. THE LIST IS THE PAGE. Landing on the pane shows every offered harness with
     no click, and the "Manage harnesses →" click-through is gone. This is the
     literal FB-20 report; asserting it mechanically is what stops the list from
     quietly retreating behind a control again.

  2. A PICK IS A DRAFT. Choosing a row changes nothing server-side until Save.
     Asserted from BOTH ends: the API still reports the old harness while the
     row is picked, and the badge + left-nav label still name the old one. Only
     after Save do all three agree on the new harness.

The clause that matters most is the negative one — the assertion that the API is
UNCHANGED after a pick. A test that only checked the end state would pass just as
happily against the old assign-on-click behaviour this replaces.

WHERE THE PANE IS. A team workspace's harness list is the Varic server's page; in the desktop
app it opens in the cloud view (the hosted page inside the app's window). The tests below
therefore load the page AS the cloud view does — no `window.varic` bridge, `varicCloudWindow`
set, not the app's own fixed-user page — against the same real backend. An old project-Settings
bookmark lands on this pane (`TestOldProjectAddress`).

Run standalone (deps: the backend's requirements + playwright + `playwright install
chromium` + a built apps/frontend/dist):

    python -m unittest \
        infra.scripts.journeys.test_browser_harness_settings -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _browser_harness as harness  # noqa: E402

# Two LISTED built-ins every project is seeded with. Both are offered in the
# UI, so either can be the assignment or the pick.
FROM_HARNESS = ('claude', 'Claude')
TO_HARNESS = ('claude_codex', 'Claude + ChatGPT')

# Every built-in the pane must render without a click. quick_fix is deliberately
# absent: it ships listed:false and stays resolvable but unoffered.
LISTED_NAMES = [
    'Claude',
    'ChatGPT',
    'Gemini',
    'Claude + ChatGPT',
    'Claude + Gemini',
    'Claude + ChatGPT + Gemini',
]

_S = {}

HOLDS_CLAUDE = """
from devtools.credresolve import write_secret
from devtools.models import Workspace
for ws in Workspace.objects.all():
    write_secret(None, 'anthropic', 'sk-ant-journey', workspace=ws, owner=ws.created_by)
out = True
"""

# The page as the desktop app's cloud view shows it (apps/desktop/lib/cloud-preload.js): that
# preload sets ONE inert boolean and no bridge, and the hosted server marks no fixed user.
CLOUD_VIEW = """
(() => {
  delete window.varic
  window.varicCloudWindow = true
  Object.defineProperty(window, '__VARIC_FIXED_USER__', { get: () => false, set: () => {} })
})()
"""


def _patch(port, path, body):
    return harness.api_patch(port, path, body)


def _workspace():
    rows = harness.api_get(_S['port'], '/api/devtools/workspaces/')
    return next(w for w in rows if w['is_active'])


def setUpModule():
    # This is a GATE: missing deps must go RED with a hint, never silently skip.
    harness.require_browser_deps()
    from playwright.sync_api import sync_playwright

    _S.update(harness.boot_stack())
    # A team that holds Claude: with nothing held the pane leads with New harness instead.
    harness.stack.orm(_S, HOLDS_CLAUDE)
    _S['pw'] = sync_playwright().start()
    _S['browser'] = _S['pw'].chromium.launch()


def tearDownModule():
    if _S.get('browser'):
        _S['browser'].close()
    if _S.get('pw'):
        _S['pw'].stop()
    harness.shutdown_stack(_S)


class _PaneTest(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import expect

        self.expect = expect
        # Start every test from a known assignment, set over the API so a
        # regression in the pane cannot quietly set up its own passing state.
        wid = _workspace()['id']
        _patch(_S['port'], f'/api/devtools/workspaces/{wid}/', {'harness_id': FROM_HARNESS[0]})
        self.ctx = harness.new_context(_S['browser'], _S, viewport={'width': 1600, 'height': 900})
        self.ctx.add_init_script(CLOUD_VIEW)
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(10_000)
        expect.set_options(timeout=10_000)
        self.open_pane()

    def open_pane(self):
        """The way a person gets there: the landing (the workspace's AI Chat or Projects), the
        workspace rail's Settings, then the Harness section."""
        page = self.page
        page.goto(f'http://127.0.0.1:{_S["port"]}/devtools')
        rail = page.get_by_role('navigation', name='Workspace', exact=True)
        rail.get_by_role('button', name='Settings', exact=True).click()
        self.open_harness_section()

    def open_harness_section(self):
        sections = self.page.get_by_role('navigation', name='Workspace settings')
        sections.get_by_role('button', name='Harness').click()
        self.expect(self.page.get_by_role('heading', level=2, name='Harness')).to_be_visible()

    def tearDown(self):
        self.ctx.close()

    def radio(self, name):
        """Resolves to the INPUT — the aria-label rides the control itself, so a
        regression that moves the name back onto the <label> wrapper (leaving the
        radio unnamed to a screen reader) fails every locator in this file."""
        return self.page.get_by_label(f'Use {name} on this workspace')

    def save_button(self):
        return self.page.get_by_role('button', name='Save', exact=True)

    def row(self, name):
        # input -> <label> -> the row.
        return self.radio(name).locator('xpath=../..')

    def row_meta(self, name):
        """The row's model line — a click target that is NOT the name link (the
        link opens the editor), so this exercises the row-click path."""
        return self.row(name).get_by_text('writes ·')

    def claiming_badges(self):
        # exact=True: the pane's own intro says "…on this workspace's tickets", and
        # a substring match counts that paragraph as a second claim.
        return self.page.get_by_text('On this workspace', exact=True)


class TestListIsThePage(_PaneTest):
    """FB-20 itself: the harnesses are on the pane, not behind a link."""

    def test_every_offered_harness_is_visible_without_a_click(self):
        expect = self.expect
        for name in LISTED_NAMES:
            expect(self.radio(name)).to_be_visible()
        # The click-through is gone, not merely relocated.
        expect(self.page.get_by_text('Manage harnesses')).to_have_count(0)
        # quick_fix stays resolvable but unoffered.
        expect(self.page.get_by_text('Quick Fix')).to_have_count(0)
        # Both group headers survive: "Your team’s" is what tells you a row is editable, and
        # that it is everyone's -- the workspace's default is never one person's own.
        expect(self.page.get_by_text('Built-in', exact=True)).to_be_visible()
        expect(self.page.get_by_text('Your team’s', exact=True)).to_be_visible()
        expect(self.page.get_by_text('Yours', exact=True)).to_have_count(0)

    def test_arrival_state_is_clean(self):
        expect = self.expect
        # The assigned row is checked, exactly one row claims the workspace, and
        # Save is inert until something is actually picked.
        expect(self.radio(FROM_HARNESS[1])).to_be_checked()
        expect(self.claiming_badges()).to_have_count(1)
        expect(self.save_button()).to_be_disabled()
        expect(self.page.get_by_text('unsaved changes')).to_have_count(0)


class TestPickIsADraft(_PaneTest):
    """The Save semantics: a pick is local until the button is pressed."""

    def test_pick_changes_nothing_until_save(self):
        expect = self.expect
        page = self.page

        # 1. Pick another harness by clicking the ROW (not the radio) — safe only
        #    because the pick is a draft.
        self.row_meta(TO_HARNESS[1]).click()
        expect(self.radio(TO_HARNESS[1])).to_be_checked()
        expect(page.get_by_text('unsaved changes')).to_be_visible()
        expect(self.save_button()).to_be_enabled()

        # 2. THE LOAD-BEARING ASSERTION: nothing has been written. The server, the
        #    badge and the left-nav label all still name the OLD harness.
        self.assertEqual(
            _workspace()['harness_id'],
            FROM_HARNESS[0],
            'a pick wrote to the server before Save was pressed',
        )
        expect(self.claiming_badges()).to_have_count(1)
        expect(
            self.row(FROM_HARNESS[1]).get_by_text('On this workspace', exact=True)
        ).to_be_visible()
        # The left nav reports the WORKSPACE, not the form.
        expect(page.locator('code').filter(has_text=FROM_HARNESS[1])).to_be_visible()

        # 3. Save — now every surface agrees on the new harness.
        self.save_button().click()
        expect(page.get_by_text('Saved ✓')).to_be_visible()
        expect(page.get_by_text('unsaved changes')).to_have_count(0)
        expect(self.save_button()).to_be_disabled()
        expect(self.claiming_badges()).to_have_count(1)
        expect(self.row(TO_HARNESS[1]).get_by_text('On this workspace', exact=True)).to_be_visible()
        expect(page.locator('code').filter(has_text=TO_HARNESS[1])).to_be_visible()
        self.assertEqual(
            _workspace()['harness_id'], TO_HARNESS[0], 'Save did not persist the picked harness'
        )

    def test_repicking_the_running_harness_clears_the_draft(self):
        expect = self.expect
        # No Cancel button by design — re-picking the row that carries the badge
        # is the revert, so it has to actually disarm Save.
        self.radio(TO_HARNESS[1]).click()
        expect(self.save_button()).to_be_enabled()
        self.radio(FROM_HARNESS[1]).click()
        expect(self.save_button()).to_be_disabled()
        expect(self.page.get_by_text('unsaved changes')).to_have_count(0)
        self.assertEqual(_workspace()['harness_id'], FROM_HARNESS[0])

    def test_reload_drops_the_draft_and_keeps_the_assignment(self):
        expect = self.expect
        self.radio(TO_HARNESS[1]).click()
        expect(self.save_button()).to_be_enabled()
        # Leaving without saving loses the pick — the documented behaviour, and
        # the same one every sibling settings section has.
        self.page.reload()
        # The section is not in the address, so a reload lands on Settings' first section;
        # going back to Harness is what a person does next.
        self.open_harness_section()
        expect(self.radio(FROM_HARNESS[1])).to_be_checked()
        expect(self.save_button()).to_be_disabled()
        self.assertEqual(_workspace()['harness_id'], FROM_HARNESS[0])


class TestRendersForAHuman(_PaneTest):
    """A rendered screenshot of the pane.

    Nothing in CI renders UI primitives, which is how a Switch shipped with its
    thumb outside its track, caught by eye. This writes a PNG so
    a new primitive gets looked at before it ships, and asserts the cheap
    mechanical part — the radio is a real, focusable, checkable control.
    """

    def test_screenshot_and_radio_is_a_real_control(self):
        expect = self.expect
        radio = self.radio(TO_HARNESS[1])
        # A real <input type=radio>, and the accessible name is ON it — not on a
        # wrapping <label>, where it names nothing (the bug this gate caught).
        self.assertEqual(radio.evaluate('el => el.tagName'), 'INPUT')
        self.assertEqual(radio.evaluate('el => el.type'), 'radio')
        # One group across BOTH lists: same name, or two rows read as checked.
        names = self.page.eval_on_selector_all(
            'input[type=radio]', 'els => [...new Set(els.map(e => e.name))]'
        )
        self.assertEqual(len(names), 1, f'harness radios span {names} — must be one group')
        radio.focus()
        expect(radio).to_be_focused()

        out = os.path.join(_S['tmp'], 'harness-settings.png')
        self.page.screenshot(path=out, full_page=True)
        self.assertTrue(os.path.getsize(out) > 0)
        print(f'\nharness settings pane screenshot: {out}')


class TestOldProjectAddress(_PaneTest):
    """Harness left the project's Settings. A bookmark to where it used to be lands on the
    workspace's Harness rather than on a project page with no such section."""

    def test_project_harness_bookmark_opens_the_workspace_pane(self):
        self.page.goto(
            f'http://127.0.0.1:{_S["port"]}/devtools?project_id={_S["pid"]}'
            '&tab=settings&section=intelligence'
        )
        self.expect(self.page.get_by_role('heading', level=2, name='Harness')).to_be_visible()
        self.expect(
            self.page.get_by_role('navigation', name='Workspace', exact=True)
        ).to_be_visible()
        self.assertNotIn('project_id', self.page.url)


if __name__ == '__main__':
    unittest.main()
