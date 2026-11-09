"""Real-BROWSER gate for what a step DECLARES (R162).

The canvas gestures are only half of building a workflow. The other half is the
contract each step publishes and the wiring that reads it:

  - what a step RETURNS, which decides whether it is a reviewer, what goes into the
    prompt as a contract, and what a later step may bind to;
  - the shape a SKILL keeps across a save — a round trip that used to silently
    destroy the thing it exists to protect;
  - what a step may DO, which starts as nothing and is offered from the engine's own
    catalog rather than a copy in the frontend;
  - a binding that will NOT resolve, which used to be invisible until you paid for
    a run.

Gestures live in test_browser_workflow_canvas.py; run cost and inputs live in
test_browser_workflow_run.py. All three share the stack in _canvas_fixture.py,
which boots it once per process.

Run standalone (deps: the backend's requirements + playwright + `playwright install
chromium` + a built apps/frontend/dist):

    python -m unittest \
        infra.scripts.journeys.test_browser_workflow_contracts -v
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _browser_harness as harness  # noqa: E402
import _canvas_fixture as fixture  # noqa: E402
from _canvas_fixture import CanvasTest, S

setUpModule = fixture.setUpModule


class TestAStepSaysWhatItReturns(CanvasTest):
    """The declared shape decides whether a step is a reviewer, goes into the prompt as
    a contract, and is what lets the next step repeat — and none of it was on screen, so
    nobody writing instructions could tell which fields a later step may read."""

    def _open(self, node_id):
        self.node(node_id).click()
        self.expect(self.page.get_by_text('RETURNS', exact=True)).to_be_visible()

    def test_the_declared_fields_are_listed_with_their_types(self):
        self._open('agree')
        panel = self.page.locator('div').filter(has_text='RETURNS').last
        for chip in [
            'findings[]',
            'file',
            'line',
            'severity : critical|warning|info',
            'agreed_by : text[]',
        ]:
            self.expect(panel.get_by_text(chip, exact=True).first).to_be_visible()

    def test_it_names_EVERY_step_that_feeds_a_fan_in(self):
        """A step with several predecessors gets one bundle keyed by step (R155). The
        canvas shows three lines arriving; only this says they arrive together."""
        self._open('agree')
        # read the sentence itself — the lens NAMES also sit on the canvas cards, so a
        # loose locator can pass without the panel saying anything
        line = self.page.get_by_text('one bundle, keyed by step', exact=False).last.inner_text()
        for lens in ['Correctness & tests', 'Security', 'Structure & duplication']:
            self.assertIn(lens, line, f'the fan-in line does not name {lens}: {line!r}')

    def test_a_second_top_level_list_is_not_shown_as_a_field_of_the_first(self):
        """`groups[]` then `left_out[]:text` means TWO top-level lists — `left_out` sits
        beside `groups`, not inside each group. Flattening them into one row is the exact
        misreading that once made a shape declare the wrong thing (R161), so the panel
        splitting them is the point of the panel."""
        self._open('group')
        panel = self.page.get_by_text('RETURNS', exact=True).locator('xpath=..')
        # the per-item row is the one labelled with the container's name
        per_item = (
            self.page.get_by_text('each groups:', exact=False).locator('xpath=..').inner_text()
        )
        self.assertIn('name', per_item)
        self.assertIn('files : text[]', per_item)
        self.assertNotIn(
            'left_out',
            per_item,
            f'a second top-level list is shown as a field of the first: {per_item!r}',
        )
        # and it keeps its [] so it still reads as a list
        self.expect(panel.get_by_text('left_out[] : text', exact=True)).to_be_visible()

    def test_it_never_advertises_a_binding_the_engine_does_not_have(self):
        """The design mock promised `{{ item.file }}`. A repeated step receives its item
        as the whole input — there is no `item` binding — so printing that token would
        send people to write instructions that silently resolve to nothing."""
        for node_id in ('agree', 'refute', 'correctness'):
            self._open(node_id)
            body = self.page.locator('body').inner_text()
            self.assertNotIn('{{ item.', body, f'{node_id} offers a token that resolves to nothing')


class TestASkillKeepsItsShape(unittest.TestCase):
    """A skill is a brief a HUMAN writes. Its declared shape was a seed-time database
    fact — the built-ins had one and nothing a user wrote ever could — and worse, the
    editor PUT {name, description, body}, which the endpoint read as "clear it". So
    opening a seeded lens and saving turned the review pipeline into a free-text step,
    silently. This drives the real editor because that is the path that broke."""

    def setUp(self):
        from playwright.sync_api import expect

        self.expect = expect
        expect.set_options(timeout=15_000)
        self.ctx = harness.new_context(S['browser'], S, viewport={'width': 1500, 'height': 1000})
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(15_000)
        self.page.goto(f'http://127.0.0.1:{S["port"]}/devtools?project_id={S["pid"]}&tab=skills')

    def tearDown(self):
        self.ctx.close()

    def _skills(self):
        return harness.api_get(S['port'], f'/api/agent/workflow/skills/?project_id={S["pid"]}')

    def _open(self, name):
        self.page.get_by_text(name, exact=True).first.click()
        self.expect(self.page.get_by_text('Returns', exact=True)).to_be_visible()

    def _save(self):
        self.page.get_by_role('button', name='Save changes').click()
        self.page.wait_for_timeout(500)

    def test_saving_a_seeded_skill_unchanged_keeps_its_shape_byte_for_byte(self):
        """The round trip. parse -> render -> serialize has to be the identity, or the
        editor becomes a NEW way to destroy the thing it exists to protect."""
        before = {s['name']: s['returns'] for s in self._skills()}
        for name in ('Group related files', 'PR Review', 'Refute the finding'):
            self.assertTrue(before[name], f'{name} declares nothing to preserve')
            self._open(name)
            # edit something ELSE — the reported path is "I renamed it and the pipeline died"
            desc = self.page.get_by_placeholder('One line on what this skill does')
            desc.fill((desc.input_value() or '') + ' (edited)')
            self._save()
            after = {s['name']: s['returns'] for s in self._skills()}
            self.assertEqual(
                after[name],
                before[name],
                f'saving {name} changed its shape: {before[name]} -> {after[name]}',
            )

    def test_a_user_can_declare_a_shape_on_a_skill_they_wrote(self):
        """The whole philosophical point: the built-ins are not special. Without this a
        user's own skill can never be a reviewer (R157) or feed a repeat (R156)."""
        page = self.page
        page.get_by_role('button', name='+ New').click()
        page.get_by_placeholder('e.g. Security review').fill('My own lens')
        page.get_by_label('Returns: A list of results').click()
        page.get_by_label('List name').fill('findings')
        page.get_by_label('Field name').first.fill('file')
        page.get_by_label('Field type').first.fill('text')
        page.get_by_role('button', name='Add field').first.click()
        page.get_by_label('Field name').nth(1).fill('line')
        page.get_by_label('Field type').nth(1).fill('number')
        page.get_by_role('button', name='Create skill').click()
        page.wait_for_timeout(600)

        mine = next(s for s in self._skills() if s['name'] == 'My own lens')
        self.assertEqual(mine['returns'], ['findings[]', 'file:text', 'line:number'])
        # and the findings field is what makes a step using it review a diff at all: the
        # engine reads the declaration, nothing else (asserted on the engine itself by
        # agentbuilder's own agent-shape tests; here, that the pane saved it).
        self.assertIn('findings[]', [f.split(':')[0] for f in mine['returns']])


class TestAStepDeclaresWhatItMayDo(CanvasTest):
    """A step used to be able to think and nothing else; anything it needed to DO arrived
    as a node type someone hardcoded. Tools invert that — and the thing worth gating is
    that the default is NOTHING, and that the canvas offers only what the engine has."""

    def _open_lens(self):
        self.node('correctness').click()
        self.expect(self.page.get_by_text('Can do', exact=True)).to_be_visible()

    def test_a_step_starts_able_to_do_nothing(self):
        """A step that can touch the world should be a choice someone made, not something
        it arrived with."""
        self._open_lens()
        self.expect(self.page.get_by_text('nothing — it only thinks', exact=False)).to_be_visible()
        box = self.page.get_by_label('Read a file')
        self.expect(box).to_be_visible()
        self.expect(box).not_to_be_checked()

    def test_ticking_one_grants_exactly_that_one(self):
        page = self.page
        self._open_lens()
        page.get_by_label('Read a file').check()
        page.get_by_role('button', name='Apply', exact=False).first.click()
        page.wait_for_timeout(250)
        nodes, _edges = self.saved()
        cfg = next(n for n in nodes if n['id'] == 'correctness')['config']['cfg']
        self.assertEqual(
            json.loads(cfg['tools']),
            ['read_file'],
            'the saved grant is not exactly what was ticked',
        )

    def test_the_canvas_offers_only_what_the_engine_has(self):
        """The catalog is SERVED, never declared in the frontend. A canvas carrying its
        own copy would offer a tool the engine does not have the moment the two drift, and
        the tool boundary is not a place to have two answers."""
        served = harness.api_get(S['port'], f'/api/agent/workflow/registry/?project_id={S["pid"]}')[
            'tools'
        ]
        self._open_lens()
        for t in served:
            self.expect(self.page.get_by_label(t['label'])).to_be_visible()
        # and nothing beyond them: no write, no command execution, nothing that changes
        self.assertTrue(
            all(t['band'] == 'read' for t in served), f'a non-read tool is being offered: {served}'
        )


class TestALinkThatWontResolveIsVisible(CanvasTest):
    """A step's IN was already checked — a binding to a missing field fails the node
    loudly. Nothing checked its OUT against what the next step needs, so the commonest way
    to break a graph was invisible until you paid for a run.

    Two checks only, and both are CERTAIN. A canvas warning that is sometimes wrong is one
    people learn to ignore, which is worse than no warning at all."""

    def _apply(self):
        self.page.get_by_role('button', name='Apply', exact=False).first.click()
        self.page.wait_for_timeout(300)

    def test_a_clean_graph_warns_about_nothing(self):
        """The seeded graph is wired correctly. A warning here would train people to
        ignore the warning, which is worse than having none."""
        self.expect(self.page.get_by_text("won't resolve", exact=False)).to_have_count(0)

    def test_binding_a_field_the_upstream_step_does_not_return(self):
        """The real case: you wire `{{ group.groups }}`, then change what that step
        returns, and the wiring dangles with nothing to say so."""
        self.node('anyleft').click()
        self.page.get_by_label('Condition field').fill('{{ group.nope }}')
        self._apply()
        self.expect(self.page.get_by_text("won't resolve", exact=False).first).to_be_visible()
        self.expect(self.node('anyleft').get_by_text('!', exact=True)).to_be_visible()
        # and it names BOTH sides plus what is actually on offer, so it is fixable
        panel = self.page.get_by_text('This step reads', exact=False).first.inner_text()
        self.assertIn('group.nope', panel)
        self.assertIn('groups[]', panel, f'the message does not say what IS returned: {panel!r}')

    def test_binding_a_step_that_cannot_reach_this_one(self):
        """A guaranteed BindingError at run time — the step is not upstream, so its output
        is not in scope no matter what it returns."""
        self.node('group').click()
        self.page.get_by_placeholder(
            'Anything specific this agent should focus on', exact=False
        ).fill('use {{ summary.body }}')
        self._apply()
        self.expect(
            self.page.get_by_text('does not run before it', exact=False).first
        ).to_be_visible()


if __name__ == '__main__':
    unittest.main()
