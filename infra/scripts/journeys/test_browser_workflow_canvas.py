"""Real-BROWSER gate for DRAWING a workflow by hand on the canvas (R162).

The canvas could draw the seeded PR-review graph — ten steps, a three-way fan-out,
a fan-in — but nobody could have drawn it. Two things were in the way, and both
were ours, not the graph library's:

  1. `nodesConnectable={false}` on <ReactFlow>. Handles rendered, `onConnect` was
     wired, and dragging one did nothing at all. There was no way to link two
     steps that already existed.
  2. Each node's ＋ button was gated on `!hasOut(id)` — it vanished the moment the
     step had ONE outgoing edge. So a fan-out (one step feeding three lenses) could
     not be built: adding the first branch destroyed the control you needed for the
     second.

Together they meant the only reachable graph shape was a chain. This gate drives
the real thing and asserts the three gestures, then SAVES and re-reads the definition
over the API — a canvas that looks right and persists a chain is the failure mode
worth catching. It also covers what the drawn graph LOOKS like afterwards: cards that
say what kind of step they are, edges you can follow, and a layout that does not
re-arrange itself under you.

Deliberately not asserted through the DOM alone: React Flow renders an edge <g>
with only `data-id`, so "there are now 2 edges" is checkable but "both leave the
grouping step" is not. The saved definition is the source of truth for that.

What a step DECLARES lives in test_browser_workflow_contracts.py; what a run costs
and asks for lives in test_browser_workflow_run.py. All three share the stack in
_canvas_fixture.py, which boots it once per process.

Run standalone (deps: the backend's requirements + playwright + `playwright install
chromium` + a built apps/frontend/dist):

    python -m unittest \
        infra.scripts.journeys.test_browser_workflow_canvas -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _canvas_fixture as fixture  # noqa: E402
from _canvas_fixture import CanvasTest

setUpModule = fixture.setUpModule


class TestFanOutFromThePlusButton(CanvasTest):
    """Bug 2: the ＋ used to disappear once a step fed anything."""

    def test_a_step_that_already_feeds_something_still_offers_add(self):
        nodes, edges = self.saved()
        src = self.a_source_with_an_edge(edges, set(self.node_ids()))
        self.reach_toolbar(src)
        # still there after the pointer left the card — the reported bug in one line
        self.expect(self.toolbar_button('Add a step after this one')).to_be_visible()
        self.expect(self.toolbar_button('Duplicate')).to_be_visible()
        self.expect(self.toolbar_button('Delete this step')).to_be_visible()

    def test_clicking_it_adds_a_SECOND_branch_from_the_same_step(self):
        nodes, edges = self.saved()
        ids = set(self.node_ids())
        src = self.a_source_with_an_edge(edges, ids)
        before = len(self.out_of(edges, src))

        self.reach_toolbar(src)
        self.toolbar_button('Add a step after this one').click()
        self.add_a_step()

        _, after_edges = self.saved()
        after = self.out_of(after_edges, src)
        self.assertEqual(
            len(after),
            before + 1,
            f'{src} still has {len(after)} outgoing edges — the ＋ did not fan out',
        )


class TestDragToConnect(CanvasTest):
    """Bug 1: nodesConnectable was false, so no drag connected anything."""

    def test_dropping_on_a_nodes_BODY_connects_it(self):
        """Not on its 7px handle — the whole node is the drop target while a
        connection is in flight, which is the only aim-able version of this."""
        nodes, edges = self.saved()
        ids = self.node_ids()
        srcs = {e.get('source') for e in edges}
        tgts = {e.get('target') for e in edges}
        # a leaf (feeds nothing) and a root (fed by nothing) that aren't the same node
        leaf = next(n for n in ids if n not in srcs)
        root = next(n for n in ids if n not in tgts and n != leaf)
        self.assertFalse(any(e.get('source') == leaf and e.get('target') == root for e in edges))

        handle = self.node(leaf).locator('.react-flow__handle.source').first
        hb = handle.bounding_box()
        self.assertIsNotNone(hb, 'the source handle is not rendered')
        tb = self.box(root)
        m = self.page.mouse
        m.move(hb['x'] + hb['width'] / 2, hb['y'] + hb['height'] / 2)
        m.down()
        # land on the CENTRE of the target's body, far from any handle
        m.move(tb['x'] + tb['width'] / 2, tb['y'] + tb['height'] / 2, steps=25)
        m.up()

        _, after = self.saved()
        self.assertTrue(
            any(e.get('source') == leaf and e.get('target') == root for e in after),
            f'dragging {leaf} → {root} body did not create an edge; edges={after}',
        )

    def test_a_step_cannot_be_wired_to_itself(self):
        nodes, edges = self.saved()
        leaf = next(n for n in self.node_ids() if n not in {e.get('source') for e in edges})
        handle = self.node(leaf).locator('.react-flow__handle.source').first
        hb = handle.bounding_box()
        tb = self.box(leaf)
        m = self.page.mouse
        m.move(hb['x'] + hb['width'] / 2, hb['y'] + hb['height'] / 2)
        m.down()
        m.move(tb['x'] + tb['width'] / 2, tb['y'] + tb['height'] / 2, steps=15)
        m.up()
        _, after = self.saved()
        self.assertFalse(
            any(e.get('source') == e.get('target') for e in after), 'a self-loop was accepted'
        )


class TestDropOnEmptyCanvas(CanvasTest):
    """The third gesture: let go over nothing and the palette opens pre-wired."""

    def test_releasing_over_empty_canvas_opens_the_step_palette(self):
        nodes, edges = self.saved()
        leaf = next(n for n in self.node_ids() if n not in {e.get('source') for e in edges})
        handle = self.node(leaf).locator('.react-flow__handle.source').first
        hb = handle.bounding_box()
        pane = self.page.locator('.react-flow__pane').bounding_box()
        m = self.page.mouse
        m.move(hb['x'] + hb['width'] / 2, hb['y'] + hb['height'] / 2)
        m.down()
        m.move(pane['x'] + pane['width'] - 130, pane['y'] + 70, steps=25)
        m.up()
        self.expect(self.page.get_by_placeholder('Search steps', exact=False)).to_be_visible()


class TestTheStepToolbar(CanvasTest):
    """The controls used to float off the node's edge, so reaching one meant leaving
    the node — which hid it. They live in a toolbar above the card now, and the
    pointer can actually get there."""

    def test_duplicate_makes_a_parallel_copy_with_the_same_wiring(self):
        """A fourth review lens IS a copy of the third with the same input and the
        same output. Anything less and a skill has to be re-picked by hand."""
        _, edges = self.saved()
        ids = set(self.node_ids())
        # a step with BOTH an input and an output, so both halves of the claim bite
        src = next(
            n
            for n in ids
            if any(e.get('target') == n for e in edges) and any(e.get('source') == n for e in edges)
        )
        feeds = {e['source'] for e in edges if e.get('target') == src}
        eats = {e['target'] for e in edges if e.get('source') == src}
        before = set(ids)

        self.reach_toolbar(src)
        self.toolbar_button('Duplicate').click()
        self.page.wait_for_timeout(300)

        _, after_edges = self.saved()
        copy = (set(self.node_ids()) - before).pop()
        self.assertEqual(
            {e['source'] for e in after_edges if e.get('target') == copy},
            feeds,
            'the copy does not read what the original reads',
        )
        self.assertEqual(
            {e['target'] for e in after_edges if e.get('source') == copy},
            eats,
            'the copy does not feed what the original feeds',
        )

    def test_delete_removes_the_step(self):
        _, edges = self.saved()
        src = self.a_source_with_an_edge(edges, set(self.node_ids()))
        self.reach_toolbar(src)
        self.toolbar_button('Delete this step').click()
        self.page.wait_for_timeout(300)
        _, after = self.saved()
        self.assertNotIn(src, set(self.node_ids()))
        self.assertFalse(
            [e for e in after if src in (e.get('source'), e.get('target'))],
            'a link to the deleted step survived',
        )


class TestAddingAStepLeavesTheGraphAlone(CanvasTest):
    """Adding a step re-ran the dagre layout over the WHOLE graph, so every node
    jumped. Re-arranging is what ⤧ Tidy is for, and it is the user's call."""

    def test_adding_from_a_steps_plus_moves_nothing_that_was_already_there(self):
        _, edges = self.saved()
        src = self.a_source_with_an_edge(edges, set(self.node_ids()))
        before = self.positions()
        self.reach_toolbar(src)
        self.toolbar_button('Add a step after this one').click()
        self.add_a_step()
        after = self.positions()
        moved = {k: (before[k], after[k]) for k in before if after.get(k) != before[k]}
        self.assertEqual(moved, {}, f'adding a step re-arranged the graph: {moved}')
        self.assertEqual(len(after), len(before) + 1, 'the new step did not land')

    def test_inserting_on_a_link_slides_only_what_follows_it(self):
        """Two adjacent steps have no gap to drop a third into, so something has to
        give — but only what is downstream, never the whole canvas."""
        before = self.positions()
        # any link's ＋; which one it is comes out of the saved graph afterwards
        self.page.get_by_title('Insert a step here').first.click()
        self.add_a_step()
        after = self.positions()
        self.assertEqual(len(after), len(before) + 1, 'the new step did not land')

        _, edges = self.saved()
        fresh = (set(after) - set(before)).pop()
        src = next(e['source'] for e in edges if e.get('target') == fresh)
        # everything at or above the insertion point must be exactly where it was
        untouched, q = set(), [src]
        while q:
            x = q.pop()
            if x in untouched:
                continue
            untouched.add(x)
            q += [e['source'] for e in edges if e.get('target') == x and e.get('source') != fresh]
        moved = {
            k: (before[k], after[k]) for k in untouched if k in before and after.get(k) != before[k]
        }
        self.assertEqual(moved, {}, f'inserting a step moved its own upstream: {moved}')


class TestACardSaysWhatKindOfStepItIs(CanvasTest):
    """The icon could not carry this: `agent`, `Classify`, `For-each` and `End loop` all
    render 🧠 in the same purple, so four different steps looked like one."""

    def _headers(self):
        return {
            r['id']: r['lines']
            for r in self.page.eval_on_selector_all(
                '.react-flow__node',
                """els => els.map(e => ({
                id: e.getAttribute('data-id'),
                lines: (e.innerText || '').split('\\n').filter(Boolean)}))""",
            )
            if r['id'] and not r['id'].startswith('band-')
        }

    def test_every_card_leads_with_its_kind(self):
        want = {
            'start': 'TRIGGER',
            'read': 'READ',
            'group': 'AGENT',
            'keep': 'TRANSFORM',
            'anyleft': 'CONDITION',
            'gate': 'GATE',
        }
        got = self._headers()
        for node_id, kind in want.items():
            self.assertEqual(
                got[node_id][0], kind, f'{node_id} does not say it is a {kind}: {got[node_id]}'
            )

    def test_steps_that_share_an_icon_no_longer_read_the_same(self):
        """The whole point. Two steps with the same glyph must still be distinguishable."""
        got = self._headers()
        self.assertEqual(got['group'][0], 'AGENT')
        self.assertNotEqual(got['keep'][0], got['group'][0])
        self.assertNotEqual(got['anyleft'][0], got['keep'][0])

    def test_the_kind_never_truncates(self):
        """It has its own line for exactly this reason — a name can be clipped, a kind
        that says 'TRANSFOR…' would be worse than no kind at all."""
        for lines in self._headers().values():
            self.assertNotIn('…', lines[0], f'a kind was clipped: {lines[0]!r}')

    def test_the_layout_constant_matches_what_actually_renders(self):
        """Dagre, the loop bands and the free-slot search all size nodes through
        `nodeHeight`. A number that drifts from the rendered height spaces the graph
        wrong — silently, because `nodesep` absorbs small errors until it does not."""
        self.page.evaluate(
            "() => { const v = document.querySelector('.react-flow__viewport');"
            "v.style.transform = 'translate(0px,0px) scale(1)'; }"
        )
        self.page.wait_for_timeout(250)
        heights = self.page.eval_on_selector_all(
            '.react-flow__node[data-id="group"], .react-flow__node[data-id="anyleft"]',
            'els => els.map(e => Math.round(e.getBoundingClientRect().height))',
        )
        self.assertIn(70, heights, f'a plain card is not 70px tall: {heights}')
        self.assertIn(89, heights, f'a two-outcome card is not 89px tall: {heights}')


class TestEdgesAreReadable(CanvasTest):
    """Two links converging on one step used to be indistinguishable from one link
    drawn twice: orthogonal routing shares corridors, and nothing said which way an
    edge ran. Curves + arrowheads fix the first; a back-link needs its own detour."""

    # sample the RENDERED path rather than parse `d` — the browser knows the curve
    _EXTENT = """(id) => {
        const p = document.querySelector(
            `.react-flow__edge[data-id="${id}"] path.react-flow__edge-path`);
        if (!p) return null;
        const L = p.getTotalLength();
        let maxY = -1e9;
        for (let i = 0; i <= 60; i++) maxY = Math.max(maxY, p.getPointAtLength(L * i / 60).y);
        return { start: p.getPointAtLength(0).y, end: p.getPointAtLength(L).y,
                 maxY, marker: p.getAttribute('marker-end') };
    }"""

    def _wire_backwards(self):
        """Wire the last step back to the first — the case that exposed this."""
        nodes, edges = self.saved()
        ids = self.node_ids()
        leaf = next(n for n in ids if n not in {e.get('source') for e in edges})
        root = next(n for n in ids if n not in {e.get('target') for e in edges} and n != leaf)
        hb = self.node(leaf).locator('.react-flow__handle.source').first.bounding_box()
        tb = self.box(root)
        # the persisted edge rows carry no id, so name the new link by diffing the DOM
        before = set(self.edge_ids())
        m = self.page.mouse
        m.move(hb['x'] + hb['width'] / 2, hb['y'] + hb['height'] / 2)
        m.down()
        m.move(tb['x'] + tb['width'] / 2, tb['y'] + tb['height'] / 2, steps=25)
        m.up()
        _, after = self.saved()
        self.assertTrue(
            any(x.get('source') == leaf and x.get('target') == root for x in after),
            f'the backwards link {leaf} -> {root} was not created',
        )
        fresh = set(self.edge_ids()) - before
        self.assertEqual(len(fresh), 1, f'expected exactly one new edge, got {fresh}')
        return fresh.pop()

    def test_a_backwards_link_detours_below_instead_of_crossing_the_row(self):
        eid = self._wire_backwards()
        ext = self.page.evaluate(self._EXTENT, eid)
        self.assertIsNotNone(ext, f'edge {eid} rendered no path')
        floor = max(ext['start'], ext['end'])
        # A bezier between a right and a left handle running right-to-left comes out
        # nearly FLAT and hides behind the steps it crosses. The dip is the fix, so
        # the assertion is on clearance, not merely on "some curvature".
        self.assertGreater(
            ext['maxY'] - floor,
            60,
            f'a backwards link is drawn through the row, not under it: {ext}',
        )

    def test_every_link_carries_an_arrowhead(self):
        """Direction has to be visible. Without it a back-link and a duplicate
        forward link look the same, which is exactly how this was reported."""
        eid = self._wire_backwards()
        ids = self.edge_ids()
        self.assertIn(eid, ids)
        for i in ids:
            ext = self.page.evaluate(self._EXTENT, i)
            self.assertTrue(ext and ext['marker'], f'edge {i} has no arrowhead')


if __name__ == '__main__':
    unittest.main()
