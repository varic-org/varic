"""Real-BROWSER gate for what a run COSTS and what it asks for (R162).

Cloud bills per token against the project's own key, and the seeded review went from
one model call to a panel of seven — so the builder has to state the size of a run
before anyone presses Run, and has to say which part of it it cannot know. The same
screen is where a workflow declares the inputs its Run dialog then builds itself
from, and where the steps that call no model at all — transform, condition — are
drawn and proved free.

Gestures live in test_browser_workflow_canvas.py; what a step declares lives in
test_browser_workflow_contracts.py. All three share the stack in _canvas_fixture.py,
which boots it once per process.

Run standalone (deps: the backend's requirements + playwright + `playwright install
chromium` + a built apps/frontend/dist):

    python -m unittest \
        infra.scripts.journeys.test_browser_workflow_run -v
"""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _canvas_fixture as fixture  # noqa: E402
from _canvas_fixture import CanvasTest

setUpModule = fixture.setUpModule


class TestARunSaysWhatItWillCost(CanvasTest):
    """Cloud bills per token against the project's own key, and the seeded review went
    from one model call to a panel of seven. A ten-fold cost change a user discovers on
    their invoice is not a change we are allowed to make quietly."""

    def test_the_builder_states_the_run_size_before_you_press_run(self):
        expect = self.expect
        line = self.page.get_by_text('model call', exact=False).first
        # The seeded graph has fixed steps AND steps that repeat per group. Both halves
        # have to show, or the number reads as the whole cost when it is the floor.
        expect(line).to_contain_text('per item')
        self.assertRegex(line.inner_text(), r'≈\d+ model calls?')

    def test_it_never_invents_a_total_it_cannot_know(self):
        """A repeating step's item count is decided while the run happens. Folding it
        into one confident number would be a made-up figure, which is worse than an
        incomplete one — so the repeat is reported separately."""
        line = self.page.get_by_text('model call', exact=False).first
        self.expect(line).to_contain_text('per item')
        text = line.inner_text()
        fixed = int(re.search(r'≈(\d+) model', text).group(1))
        agents = self.page.locator('.react-flow__node').count()
        self.assertLess(
            fixed, agents, 'every step was counted as one call, including the repeating ones'
        )


class TestAWorkflowCanDeclareWhatItAsksFor(CanvasTest):
    """The trigger carried ONE hardcoded PR field, so every variant of a workflow was a
    copy of it and the copies drift. Inputs are declared now, and the Run dialog builds
    itself from the declaration."""

    def _open_trigger(self):
        self.node('start').click()
        self.expect(self.page.get_by_text('Asks for', exact=True)).to_be_visible()

    def test_the_seeded_graph_still_asks_for_its_PR(self):
        """A graph that needs a PR and declares nothing gets the PR input synthesized —
        today's behaviour is a CASE of the general rule, not a second path beside it.
        Two paths is exactly how the old one drifted."""
        self.page.get_by_role('button', name='▶ Run').click()
        self.expect(self.page.get_by_label('PR number or URL')).to_be_visible()

    def test_a_declared_input_is_what_the_run_dialog_asks_for(self):
        page = self.page
        self._open_trigger()
        page.get_by_role('button', name='＋ Add an input').click()
        page.get_by_label('Input name').last.fill('service')
        page.get_by_label('Input label').last.fill('Which service')
        page.get_by_role('button', name='Apply', exact=False).first.click()
        page.wait_for_timeout(300)
        page.get_by_role('button', name='▶ Run').click()
        self.expect(page.get_by_label('Which service')).to_be_visible()

    def test_a_required_input_left_blank_refuses_before_spending_anything(self):
        """Running with a hole means the step that needed it fails halfway through, after
        the earlier steps have already been paid for."""
        self.page.get_by_role('button', name='▶ Run').click()
        run = self.page.get_by_role('button', name='▶ Run').last
        self.expect(run).to_be_disabled()


class TestTheCheapStepsAreDrawable(CanvasTest):
    """Shaping data and deciding a branch used to cost a MODEL CALL each: the only way to
    sort a list on this canvas was to ask an LLM to sort it and hope, and the only way to
    ask "is this list empty" was a Classify node. Both are now steps you can draw."""

    def _add(self, search, label):
        """Add a step and return ITS node id.

        The seeded review graph now contains a transform and a condition of its own, so
        "the transform node" is no longer unique — a test that grabs the first one of a
        type asserts against the seed instead of what it just drew."""
        before = set(self.node_ids())
        self.page.get_by_role('button', name='＋ Add step').click()
        palette = self.page.get_by_role('listbox', name='Step palette')
        self.expect(palette).to_be_visible()
        self.page.get_by_placeholder('Search steps', exact=False).fill(search)
        # Scoped to the PALETTE by role. The previous locator walked up from the search
        # box with `xpath=../../..` and landed on the TOOLBAR — the palette is
        # position:fixed and rendered as a sibling, so it was never a descendant — and the
        # clicks quietly hit nothing.
        palette.get_by_role('option', name=label, exact=False).first.click()
        self.page.wait_for_timeout(300)
        fresh = set(self.node_ids()) - before
        assert len(fresh) == 1, f'expected one new node, got {fresh}'
        return fresh.pop()

    def test_a_transform_is_configured_without_a_model(self):
        page = self.page
        node_id = self._add('dedup', 'Transform')
        page.get_by_label('Transform operation').select_option('dedupe')
        page.get_by_label('Field').fill('file')
        page.get_by_role('button', name='Apply', exact=False).first.click()
        page.wait_for_timeout(200)
        nodes, _edges = self.saved()
        cfg = next(n for n in nodes if n['id'] == node_id)['config']['cfg']
        self.assertEqual(cfg['op'], 'dedupe')
        self.assertEqual(cfg['by'], 'file')
        # no model, and no skill: that is the entire point of the step existing
        self.assertFalse(cfg.get('model'), 'a transform must not carry a model')
        self.assertFalse(cfg.get('skills'), 'a transform must not carry a skill')

    def test_a_condition_draws_as_a_two_way_branch(self):
        """It reuses the decision shape the canvas already has, so there is no new
        routing and nothing new to learn — only the decider is different."""
        page = self.page
        node_id = self._add('only if', 'Only if')
        page.get_by_label('Condition field').fill('findings')
        page.get_by_label('Condition comparison').select_option('not_empty')
        page.get_by_role('button', name='Apply', exact=False).first.click()
        page.wait_for_timeout(200)
        nodes, _edges = self.saved()
        c = next(n for n in nodes if n['id'] == node_id)
        self.assertEqual(c['config']['cfg']['field'], 'findings')
        self.assertEqual(c['config']['cfg']['is'], 'not_empty')
        # both ways out are on the card, each with its own ＋
        node = self.node(node_id)
        node.hover()
        self.expect(node.get_by_text('yes', exact=True)).to_be_visible()
        self.expect(node.get_by_text('no', exact=True)).to_be_visible()

    def test_neither_step_counts_toward_the_model_bill(self):
        """The run-cost line is the only thing on the canvas that says what a run costs.
        A free step counted there would make the number meaningless."""
        line = self.page.get_by_text('model call', exact=False).first
        self.expect(line).to_contain_text('per item')
        before = line.inner_text()
        self._add('dedup', 'Transform')
        self._add('only if', 'Only if')
        self.expect(
            line, 'a step that calls no model changed the model-call estimate'
        ).to_have_text(before)


if __name__ == '__main__':
    unittest.main()
