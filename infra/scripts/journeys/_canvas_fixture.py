"""Shared real-stack fixture for the workflow-canvas gates (R162).

The canvas gates are split by behaviour across `test_browser_workflow_*.py`, but the
thing they drive is expensive: a server serving the built SPA over a fixture repo, plus
a Chromium. Booting that per module would cost more than the tests do.

So the stack boots ONCE PER PROCESS. `setUpModule` is idempotent and every canvas
module aliases it; teardown hangs off `atexit` rather than `tearDownModule`, because a
per-module teardown would close the stack the next module still needs.

`setUpModule` saves one graph (`_canvas_graph`) and `CanvasTest` restores it in `setUp`,
so a test never inherits the graph the previous one drew — across modules as much as
within one.
"""

import atexit
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _browser_harness as harness  # noqa: E402
import _canvas_graph  # noqa: E402

S = {}


def _put(path, body):
    return harness.api_put(S['port'], path, body)


def _saved_graph():
    """The canvas graph, saved as this project's own workflow."""
    skills = harness.api_get(S['port'], f'/api/agent/workflow/skills/?project_id={S["pid"]}')
    body = {
        'project_id': S['pid'],
        'name': _canvas_graph.NAME,
        'nodes': _canvas_graph.graph({s['name']: s['id'] for s in skills}),
        'edges': _canvas_graph.EDGES,
        'is_active': True,
    }
    return harness.api_post(S['port'], '/api/agent/workflow/definitions/', body)


def setUpModule():
    if S:
        return
    # This is a GATE: missing deps must go RED with a hint, never silently skip.
    harness.require_browser_deps()
    from playwright.sync_api import sync_playwright

    S.update(harness.boot_stack())
    S['pw'] = sync_playwright().start()
    S['browser'] = S['pw'].chromium.launch()
    # The pristine graph, kept so every test can start from it.
    d = _saved_graph()
    S['def_id'] = d['id']
    S['pristine'] = {
        'project_id': S['pid'],
        'name': d['name'],
        'nodes': d['nodes'],
        'edges': d['edges'],
        'is_active': d.get('is_active', True),
    }
    atexit.register(_shutdown)


def _shutdown():
    if S.get('browser'):
        S['browser'].close()
    if S.get('pw'):
        S['pw'].stop()
    harness.shutdown_stack(S)


class CanvasTest(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import expect

        self.expect = expect
        expect.set_options(timeout=15_000)
        self.ctx = harness.new_context(S['browser'], S, viewport={'width': 1700, 'height': 1000})
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(15_000)
        # Restore the graph first: these tests save, and a test must not inherit the
        # graph the previous one drew.
        self.def_id = S['def_id']
        _put(f'/api/agent/workflow/definitions/{self.def_id}/', S['pristine'])
        self.page.goto(f'http://127.0.0.1:{S["port"]}/devtools?project_id={S["pid"]}&tab=workflows')
        # Open it into the builder.
        self.page.get_by_text(S['pristine']['name'], exact=True).first.click()
        expect(self.page.locator('.react-flow__node').first).to_be_visible()

    def tearDown(self):
        self.ctx.close()

    # ── canvas helpers ────────────────────────────────────────────────────────
    def node(self, node_id):
        return self.page.locator(f'.react-flow__node[data-id="{node_id}"]')

    def edge_ids(self):
        return self.page.eval_on_selector_all(
            '.react-flow__edge', 'els => els.map(e => e.getAttribute("data-id"))'
        )

    def positions(self):
        """Every step's on-canvas position, read from what React Flow actually drew."""
        return self.page.eval_on_selector_all(
            '.react-flow__node',
            """els => {
            const out = {};
            for (const e of els) {
                const m = /translate\\(([-0-9.]+)px, *([-0-9.]+)px\\)/.exec(e.style.transform || '');
                if (m) out[e.getAttribute('data-id')] = [Math.round(+m[1]), Math.round(+m[2])];
            }
            return out;
        }""",
        )

    def reach_toolbar(self, node_id):
        """Hover the step, then WALK the pointer up off the card and onto its toolbar.

        This is the whole test in three lines: the toolbar sits outside the node's own
        box, so a naive show-on-hover hides it the instant the pointer crosses the gap
        and the buttons can never be clicked. Playwright's .click() would auto-hover the
        button and hide the failure, so the journey is driven by hand.
        """
        node = self.node(node_id)
        node.hover()
        b = node.bounding_box()
        m = self.page.mouse
        m.move(b['x'] + b['width'] - 30, b['y'] + 6)
        m.move(b['x'] + b['width'] - 30, b['y'] - 14, steps=8)
        self.page.wait_for_timeout(120)
        return node

    def toolbar_button(self, label):
        return self.page.get_by_title(label, exact=False)

    def add_a_step(self):
        """Pick 'Human gate' out of the open palette."""
        self.expect(self.page.get_by_placeholder('Search steps', exact=False)).to_be_visible()
        self.page.get_by_placeholder('Search steps', exact=False).fill('gate')
        self.page.get_by_text('Human gate', exact=False).first.click()
        self.page.wait_for_timeout(250)

    def node_ids(self):
        return self.page.eval_on_selector_all(
            '.react-flow__node', 'els => els.map(e => e.getAttribute("data-id"))'
        )

    def box(self, node_id):
        b = self.node(node_id).bounding_box()
        self.assertIsNotNone(b, f'node {node_id} has no box')
        return b

    def saved(self):
        """Save the draft and read the definition back over the API."""
        self.page.get_by_role('button', name='Save draft').click()
        self.expect(self.page.get_by_text('Saved draft ✓')).to_be_visible()
        d = harness.api_get(
            S['port'], f'/api/agent/workflow/definitions/{self.def_id}/?project_id={S["pid"]}'
        )
        return d['nodes'], d['edges']

    def out_of(self, edges, node_id):
        return [e for e in edges if e.get('source') == node_id]

    def a_source_with_an_edge(self, edges, node_ids):
        """A node that ALREADY feeds something — the case both bugs lived in."""
        for e in edges:
            if e.get('source') in node_ids and e.get('target') in node_ids:
                return e['source']
        self.fail('the graph has no connected pair to fan out from')
