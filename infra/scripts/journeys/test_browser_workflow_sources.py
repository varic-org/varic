"""Real-BROWSER gate for WHICH of the project's sources an agent step may ask (R325/R330).

The one switch became a mode: *Don't use sources* / *Use every source* (what every seeded
step ships with) / *Use only these*, a MULTI-SELECT of the project's by-address
connections. The stored form is the engines' — `use_project_sources: 'true'` stays the
on-bit and `sources_selected` is a JSON array of connection ids, present ONLY in the third
mode — so the thing worth gating is the round trip through the real inspector: what a
seeded node opens as, what Apply writes for each mode, that Off and Every-source DELETE
the key rather than emptying it (a present-and-empty value turns an unedited seeded node
into a byte-mismatch the seed upgrade skips), and what the list says about a source that
was turned off or deleted after it was ticked.

Sources are seeded through the real local API and removed again after each test, so the
count the field reports is the count this test made. Every saved shape is read back over
the API, never from the DOM: a picker that looks right and persists the wrong key is the
failure this exists to catch.

What a step DECLARES lives in test_browser_workflow_contracts.py; gestures in
test_browser_workflow_canvas.py; run cost in test_browser_workflow_run.py. All four share
the stack in _canvas_fixture.py, which boots it once per process.

Run standalone (deps: the backend's requirements + playwright + `playwright install
chromium` + a built apps/frontend/dist):

    python -m unittest \
        infra.scripts.journeys.test_browser_workflow_sources -v
"""

import json
import os
import sys
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _browser_harness as harness  # noqa: E402
import _canvas_fixture as fixture  # noqa: E402
from _canvas_fixture import CanvasTest, S

setUpModule = fixture.setUpModule

NODE = 'correctness'
CONNECTIONS = '/api/agent/workflow/connections/'


def _delete(path):
    return harness.api_delete(S['port'], path)


def _source(name, port):
    """One by-address connection on the fixture project. The address is a closed port:
    nothing here dials, and the picker must list a source whether or not it answers."""
    return harness.api_post(
        S['port'],
        CONNECTIONS,
        {
            'project_id': S['pid'],
            'integration': 'http',
            'name': name,
            'public_config': {'transport': 'http', 'url': f'http://127.0.0.1:{port}/mcp'},
            'secrets': {},
        },
    )


class SourcesTest(CanvasTest):
    """Two sources exist BEFORE the builder mounts — it fetches connections once, on
    mount, so a row seeded after navigation would not be in the list."""

    def setUp(self):
        self.acme = _source('acme logs', 1)
        self.sentry = _source('sentry', 2)
        for row in (self.acme, self.sentry):
            self.addCleanup(self._drop, row['id'])
        super().setUp()

    def _drop(self, conn_id):
        try:
            _delete(f'{CONNECTIONS}{conn_id}/?project_id={S["pid"]}')
        except urllib.error.HTTPError as e:
            if e.code != 404:  # a test that deleted it itself is not a leak
                raise

    # ── the inspector ─────────────────────────────────────────────────────────
    def open_node(self):
        self.node(NODE).click()
        self.expect(self.page.get_by_text('Sources', exact=True)).to_be_visible()

    def reopen(self):
        """Leave and come back the way a user does — a fresh load of the persisted
        definition, so the form is built from what was SAVED, not from React state."""
        self.page.goto(f'http://127.0.0.1:{S["port"]}/devtools?project_id={S["pid"]}&tab=workflows')
        self.page.get_by_text(S['pristine']['name'], exact=True).first.click()
        self.expect(self.page.locator('.react-flow__node').first).to_be_visible()
        self.open_node()

    def mode(self, label):
        self.page.get_by_label(label).check()

    def apply(self):
        self.page.get_by_role('button', name='Apply', exact=False).first.click()
        self.page.wait_for_timeout(250)

    def apply_button(self):
        return self.page.get_by_role('button', name='Apply', exact=False).first

    def saved_cfg(self):
        nodes, _edges = self.saved()
        return next(n for n in nodes if n['id'] == NODE)['config']['cfg']

    # ── the sources control ───────────────────────────────────────────────────────
    #
    # A MULTI-SELECT, not a column of checkboxes. Its trigger names what is chosen and its
    # list ticks and unticks, so a journey opens it once, clicks the rows it wants — the
    # list stays open, which is what multiple selection is for — and closes it. NOTHING here
    # is a native control: the trigger is a button and the rows are listbox options.

    def sources(self):
        return self.page.get_by_role('combobox', name='Sources this step may ask')

    def option(self, label):
        return self.page.get_by_role('option', name=label, exact=False)

    def open_list(self):
        """Press the field's clear strip, beside the chevron. The trigger is a transparent
        button over the whole field, so any point opens it — but the chips sit above it and
        a blind centre-click could land on one of their Remove buttons."""
        box = self.control()
        size = box.bounding_box()
        box.click(position={'x': size['width'] - 14, 'y': size['height'] / 2})

    def pick(self, *labels):
        """Open the list, toggle each row by name, close it."""
        self.open_list()
        for label in labels:
            self.option(label).click()
        self.page.keyboard.press('Escape')

    def control(self):
        """The bordered box: the chips AND the trigger. The chips are the trigger's
        siblings, not its children — each carries its own Remove button, and a button
        inside a button is markup no screen reader agrees about."""
        return self.page.locator('[data-scope="select"][data-part="control"]')

    def chosen(self):
        """The chips, as one string. Read from the chips themselves rather than the box:
        the trigger inside it is a transparent button carrying the same names for the
        accessibility tree, and counting those twice would hide a real duplicate."""
        return '\n'.join(self.control().locator('[data-chip]').all_inner_texts())

    def remove_chip(self, label):
        self.page.get_by_role('button', name=f'Remove {label}', exact=True).click()

    def expect_chosen(self, *labels):
        for label in labels:
            self.assertIn(label, self.chosen(), f'{label} is not on the trigger: {self.chosen()!r}')

    def expect_not_chosen(self, *labels):
        for label in labels:
            self.assertNotIn(label, self.chosen(), f'{label} is on the trigger: {self.chosen()!r}')

    def save_only_these(self, *labels):
        """The state journeys c/f/g start from: only-these with `labels` chosen, saved."""
        self.open_node()
        self.mode('Use only these')
        self.pick(*labels)
        self.apply()
        return self.saved_cfg()


class TestASeededStepOpensAsEverySource(SourcesTest):
    """Every seeded agent step ships with `use_project_sources: 'true'` and no selection
    key. The form must open that as *Use every source* — and the old single checkbox, the
    thing this replaced, must be gone rather than sitting beside the new field."""

    def test_the_every_source_radio_is_checked_and_the_count_is_the_projects(self):
        self.open_node()
        pristine = next(n for n in S['pristine']['nodes'] if n['id'] == NODE)['config']['cfg']
        self.assertEqual(pristine.get('use_project_sources'), 'true', pristine)
        self.assertNotIn('sources_selected', pristine, 'the seed must never write the key')
        self.expect(self.page.get_by_label('Use every source')).to_be_checked()
        self.expect(self.page.get_by_label("Don't use sources")).not_to_be_checked()
        self.expect(self.page.get_by_label('Use only these')).not_to_be_checked()
        self.expect(self.page.get_by_text('2 connected', exact=True)).to_be_visible()

    def test_the_old_single_switch_is_gone(self):
        self.open_node()
        for name in ("Use the project's sources", 'Use the project’s sources'):
            self.expect(self.page.get_by_role('option', name=name)).to_have_count(0)
            self.expect(self.page.get_by_text(name, exact=False)).to_have_count(0)
        # and the list is NOT drawn in every-source mode — there is nothing to tick
        self.expect(self.sources()).to_have_count(0)

    def test_the_three_modes_are_one_radio_group(self):
        """Three radios sharing one `name` inside a labelled radiogroup: the browser gives
        exactly-one-checked and arrow-key roving for free, and a reader hears the group."""
        self.open_node()
        group = self.page.get_by_role('radiogroup', name='Sources this step may ask')
        self.expect(group).to_have_count(1)
        names = group.get_by_role('radio').evaluate_all('els => els.map(e => e.name)')
        self.assertEqual(len(names), 3, names)
        self.assertEqual(len(set(names)), 1, f'radios do not share one name: {names}')


class TestApplyWritesTheStoredForm(SourcesTest):
    """What each mode persists — read back over the API after a real Save."""

    def test_only_these_writes_the_on_bit_plus_the_ticked_ids(self):
        cfg = self.save_only_these('acme logs')
        self.assertEqual(cfg.get('use_project_sources'), 'true', cfg)
        self.assertEqual(json.loads(cfg['sources_selected']), [self.acme['id']], cfg)

    def test_every_source_deletes_the_key_and_keeps_the_on_bit(self):
        self.save_only_these('acme logs')
        self.reopen()
        self.expect(self.page.get_by_label('Use only these')).to_be_checked()
        self.expect_chosen('acme logs')
        self.mode('Use every source')
        self.apply()
        cfg = self.saved_cfg()
        self.assertEqual(cfg.get('use_project_sources'), 'true', cfg)
        self.assertNotIn('sources_selected', cfg, f'the key must be DELETED, not emptied: {cfg!r}')

    def test_off_writes_an_empty_switch_and_no_key(self):
        self.save_only_these('sentry')
        self.reopen()
        self.mode("Don't use sources")
        self.apply()
        cfg = self.saved_cfg()
        self.assertEqual(cfg.get('use_project_sources'), '', cfg)
        self.assertNotIn('sources_selected', cfg, cfg)


class TestOnlyTheseWithNothingTickedCannotBeSaved(SourcesTest):
    """The engine would offer nothing and the node would say so only in the JSON."""

    def test_the_red_line_shows_and_apply_is_disabled(self):
        self.open_node()
        self.mode('Use only these')
        self.expect(self.page.get_by_text('0 of 2 ticked', exact=True)).to_be_visible()
        self.expect(self.page.get_by_text('Tick at least one source', exact=False)).to_be_visible()
        self.expect(self.apply_button()).to_be_disabled()
        # ticking one is what lifts it
        self.pick('sentry')
        self.expect(self.page.get_by_text('1 of 2 ticked', exact=True)).to_be_visible()
        self.expect(self.page.get_by_text('Tick at least one source', exact=False)).to_have_count(0)
        self.expect(self.apply_button()).to_be_enabled()


class TestASourceThatChangedAfterItWasTicked(SourcesTest):
    """Integrations is the other hand on these rows. The list has to say what happened
    there without silently dropping the tick — the id is what is stored."""

    def test_a_source_turned_off_in_integrations_says_so_and_stays_ticked(self):
        self.save_only_these('acme logs')
        harness.api_post(
            S['port'],
            f'{CONNECTIONS}{self.acme["id"]}/enabled/?project_id={S["pid"]}',
            {'enabled': False},
        )
        self.reopen()
        self.expect_chosen('acme logs')
        # the reason rides the row, so the list is where it is read
        self.open_list()
        self.expect(
            self.page.get_by_text('Turned off in Integrations', exact=False)
        ).to_be_visible()
        self.page.keyboard.press('Escape')
        # the other row is untouched
        self.expect_not_chosen('sentry')

    def test_a_deleted_source_is_named_by_id_still_ticked_and_leaves_when_unticked(self):
        cfg = self.save_only_these('acme logs', 'sentry')
        self.assertEqual(
            sorted(json.loads(cfg['sources_selected'])),
            sorted([self.acme['id'], self.sentry['id']]),
        )
        _delete(f'{CONNECTIONS}{self.acme["id"]}/?project_id={S["pid"]}')
        self.reopen()
        ghost_name = f'Source #{self.acme["id"]}'
        self.expect_chosen(ghost_name)
        self.open_list()
        self.expect(self.page.get_by_text('Removed from Integrations', exact=False)).to_be_visible()
        self.expect(self.page.get_by_text('2 of 2 ticked', exact=True)).to_be_visible()
        # A removed row is listed only while it is chosen — unchoosing is how it leaves, so
        # the row is gone the same render.
        self.option(ghost_name).click()
        self.expect(self.page.get_by_role('option', name=ghost_name)).to_have_count(0)
        self.page.keyboard.press('Escape')
        self.expect(self.page.get_by_text('1 of 1 ticked', exact=True)).to_be_visible()
        self.apply()
        cfg = self.saved_cfg()
        self.assertEqual(json.loads(cfg['sources_selected']), [self.sentry['id']], cfg)


if __name__ == '__main__':
    unittest.main()
