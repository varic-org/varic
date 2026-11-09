"""The stack, the browser and the page object the Integrations gate drives — everything
its journeys stand on, and no journey of its own.

UNDERSCORED SO NOTHING DISCOVERS IT. `test_gate.py` and preflight run
`test_browser_integrations`; a second discovered module would boot a SECOND stack in the
same process, which is the collision that made two green gates fail when run together.
Split out on 2026-09-18 when the journeys crossed the 500-line ceiling: the scaffolding is
the half that does not grow with them.
"""

import atexit
import os
import sys
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _browser_harness as harness  # noqa: E402

S = {}

CONNECTIONS = '/api/agent/workflow/connections/'


def setUpModule():
    if S:
        return
    # This is a GATE: missing deps go RED with a hint, never a silent skip.
    harness.require_browser_deps()
    from playwright.sync_api import sync_playwright

    S.update(harness.boot_stack())
    S['pw'] = sync_playwright().start()
    S['browser'] = S['pw'].chromium.launch(headless=True)
    atexit.register(_shutdown)


def _shutdown():
    for key, closer in (('browser', lambda b: b.close()), ('pw', lambda p: p.stop())):
        if S.get(key):
            try:
                closer(S[key])
            except Exception:
                pass
    harness.shutdown_stack(S)


def _delete(conn_id):
    try:
        return harness.api_delete(S['port'], f'{CONNECTIONS}{conn_id}/?project_id={S["pid"]}')
    except urllib.error.HTTPError as e:
        if e.code != 404:  # a test that removed it itself is not a leak
            raise


def _rows():
    return harness.api_get(S['port'], f'{CONNECTIONS}?project_id={S["pid"]}')


class IntegrationsCase(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import expect

        self.expect = expect
        expect.set_options(timeout=15_000)
        self.ctx = harness.new_context(S['browser'], S, viewport={'width': 1440, 'height': 1000})
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(15_000)
        self.open()

    def tearDown(self):
        self.ctx.close()

    def open(self):
        """Integrations are connected once per workspace: from the landing (the workspace's
        AI Chat or Projects), the workspace rail's Integrations -- the way a person gets there."""
        self.page.goto(f'http://127.0.0.1:{S["port"]}/devtools')
        rail = self.page.get_by_role('navigation', name='Workspace', exact=True)
        rail.get_by_role('button', name='Integrations', exact=True).click()
        self.expect(self.page.get_by_role('heading', level=2, name='Databases')).to_be_visible()

    def section(self, group):
        return self.page.locator(f'section[aria-labelledby="connections-{group}"]')
