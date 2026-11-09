"""The API-surface gate must FAIL on a regression — a gate that cannot go red is decoration.

Check A (every UI path is served) over a synthetic surface, plus the two ways the gate can go
BLIND rather than green: a moved router mount, and a UI that stopped writing its URLs in a
form the scan can read. Check B (the contract table) is `test_contract_surface.py`.

Run: python3 -m unittest discover -s infra/scripts -p 'test_check_*.py'
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import check_api_parity as gate  # noqa: E402


class Normalize(unittest.TestCase):
    def test_keeps_the_full_path(self):
        # Full paths, not prefix-relative: routers are mounted at different depths.
        self.assertEqual(
            gate.normalize('/api/devtools/preview/live/?project_id=1'), '/api/devtools/preview/live'
        )

    def test_template_hole_becomes_one_wildcard(self):
        self.assertEqual(
            gate.normalize('/api/devtools/projects/${id}/runs/'), '/api/devtools/projects/*/runs'
        )

    def test_hole_containing_parens_and_nesting_is_one_segment(self):
        # The case a character-class regex truncates at the `(`, inventing a phantom mismatch.
        self.assertEqual(
            gate.normalize('/api/devtools/invitations/${encodeURIComponent(token)}/accept/'),
            '/api/devtools/invitations/*/accept',
        )
        self.assertEqual(gate.normalize('/a/${x ? `${y}` : z}/b'), '/a/*/b')

    def test_path_params_from_either_backend_style(self):
        self.assertEqual(gate.normalize('/projects/{project_id}/jobs/'), '/projects/*/jobs')
        self.assertEqual(gate.normalize('/projects/:id/jobs/'), '/projects/*/jobs')


class LiteralExtraction(unittest.TestCase):
    def test_finds_paths_in_all_three_quote_styles(self):
        src = (
            "api.get('/api/devtools/a/')\n"
            'api.post("/api/devtools/b/")\n'
            'fetch(`/api/devtools/c/${id}/d`)\n'
        )
        self.assertEqual(
            set(gate._literals(src, '/api/devtools')),
            {'/api/devtools/a', '/api/devtools/b', '/api/devtools/c/*/d'},
        )

    def test_ignores_unrelated_strings(self):
        self.assertEqual(list(gate._literals("const s = 'hello world'", '/api/devtools')), [])


class Matching(unittest.TestCase):
    def test_params_named_differently_on_the_two_sides_still_match(self):
        # The only fuzz that is needed, and `normalize` has already done it.
        self.assertEqual(gate.normalize('/p/{id}/x'), gate.normalize('/p/{project_id}/x'))
        self.assertTrue(gate._matches('/p/*/x', {'/p/*/x'}))

    def test_a_route_wildcard_does_NOT_swallow_a_literal_call_segment(self):
        # `/tickets/{ticket_id}/` must not report `/tickets/batch/` as served: the framework
        # routes that URL to the id handler, which then looks up a ticket called "batch".
        self.assertFalse(gate._matches('/p/batch/x', {'/p/*/x'}))

    def test_segment_count_must_agree(self):
        self.assertFalse(gate._matches('/p/*/x/y', {'/p/*/x'}))

    def test_unknown_path_does_not_match(self):
        self.assertFalse(gate._matches('/nope', {'/p/*/x'}))


class DecoratorParsing(unittest.TestCase):
    def test_body_runs_to_the_next_decorator(self):
        src = (
            "@router.get('/a/')\ndef a():\n    return _proxy('GET', '/api/x/a/')\n\n"
            "@router.post('/b/')\ndef b():\n    return 1\n"
        )
        got = gate._decorators(src)
        self.assertEqual([(m, p) for m, p, _ in got], [('GET', '/a/'), ('POST', '/b/')])
        self.assertIn("_proxy('GET', '/api/x/a/')", got[0][2])
        self.assertNotIn('_proxy', got[1][2])

    def test_one_operation_on_several_methods_is_a_route_on_each(self):
        src = "@api.api_operation(\n    ['GET', 'HEAD'],\n    '/version/',\n)\ndef v():\n    return 1\n"
        got = gate._decorators(src)
        self.assertEqual([(m, p) for m, p, _ in got], [('GET', '/version/'), ('HEAD', '/version/')])

    def test_stacked_decorators_share_the_following_body(self):
        # Two routes on one handler: the first chunk holds no `def`, so it must merge forward
        # rather than be read as a bodiless handler that proxies nowhere.
        src = (
            "@router.get('/a/')\n@router.get('/b/')\ndef both():\n"
            "    return _proxy('GET', '/api/x/a/')\n"
        )
        got = gate._decorators(src)
        self.assertEqual(len(got), 2)
        for _, _, body in got:
            self.assertIn('_proxy', body)


class UiScanResolvesConstBases(unittest.TestCase):
    """Without this the whole /api/agent surface reads as ZERO calls — the gate's blind spot
    was not an edge case there, it was the entire surface."""

    def setUp(self):
        self._root = gate.ROOT

    def tearDown(self):
        gate.ROOT = self._root

    def _scan(self, source, prefix):
        tmp = tempfile.mkdtemp()
        src = os.path.join(tmp, gate.UI_DIR)
        os.makedirs(src)
        with open(os.path.join(src, 'svc.ts'), 'w') as fh:
            fh.write(source)
        gate.ROOT = tmp
        return set(gate.ui_calls(prefix))

    def test_a_base_constant_is_resolved_into_the_calls_built_from_it(self):
        found = self._scan(
            "const BASE = '/api/agent/workflow'\n"
            'api.get(`${BASE}/registry/`)\n'
            'api.get(`${BASE}/runs/${runId}/`)\n',
            '/api/agent/workflow',
        )
        self.assertEqual(found, {'/api/agent/workflow/registry', '/api/agent/workflow/runs/*'})

    def test_the_bare_base_declaration_is_not_itself_a_call(self):
        found = self._scan("const BASE = '/api/agent/workflow'\n", '/api/agent/workflow')
        self.assertEqual(found, set())


class GateFiresOnRegression(unittest.TestCase):
    """Check A end to end, over one synthetic surface."""

    def setUp(self):
        self._saved = {
            n: getattr(gate, n)
            for n in (
                'SURFACES',
                'DECLARED_UNSERVED',
                '_assert_anchors',
                'paths',
                'ui_calls',
                'check_contract_surface',
                'contract_rows',
            )
        }
        gate._assert_anchors = lambda: []
        gate.DECLARED_UNSERVED = {}
        gate.check_contract_surface = lambda: []
        gate.contract_rows = lambda: []

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(gate, name, value)

    def _run(self, served, calls, floor=0):
        gate.SURFACES = (
            gate.Surface(
                name='fake',
                ui_prefix='/api/x',
                files=('BACKEND',),
                prefix='/api/x',
                anchors=(),
                min_ui_calls=floor,
            ),
        )
        gate.paths = lambda rels, prefix: set(served)
        gate.ui_calls = lambda prefix, *_: dict.fromkeys(calls, 'fake.tsx:1')
        return gate.main([])

    def test_red_when_the_backend_lacks_a_route_the_ui_calls(self):
        self.assertEqual(self._run(served=['/a'], calls=['/a', '/b']), 1)

    def test_green_when_it_serves_everything(self):
        self.assertEqual(self._run(served=['/a', '/b'], calls=['/a', '/b']), 0)

    def test_declaring_a_gap_makes_it_green_again(self):
        gate.DECLARED_UNSERVED = {'/b': 'not served on purpose'}
        self.assertEqual(self._run(served=['/a'], calls=['/a', '/b']), 0)

    def test_a_declaration_the_ui_no_longer_needs_is_red(self):
        gate.DECLARED_UNSERVED = {'/gone': 'not served on purpose'}
        self.assertEqual(self._run(served=['/a'], calls=['/a']), 1)

    def test_routes_the_ui_never_calls_are_not_required_of_it(self):
        # The runner<->backend machine traffic the UI never names.
        self.assertEqual(self._run(served=['/a', '/runner/next-job'], calls=['/a']), 0)

    def test_a_ui_scan_that_went_blind_fails_instead_of_reporting_a_green_void(self):
        self.assertEqual(self._run(served=['/a'], calls=[], floor=5), 1)

    def test_a_moved_router_mount_fails_loudly_instead_of_going_green(self):
        gate._assert_anchors = lambda: ['workflow router mount moved']
        self.assertEqual(self._run(served=[], calls=[]), 1)

    def test_a_contract_endpoint_nothing_serves_is_red(self):
        gate.check_contract_surface = lambda: ['GET /api/x/runner/gone is in the contract']
        self.assertEqual(self._run(served=['/a'], calls=['/a']), 1)


class RealRepoIsGreen(unittest.TestCase):
    def test_the_gate_passes_on_the_repo_as_committed(self):
        """If this goes red, a route the UI or the contract names is not served."""
        self.assertEqual(gate.main([]), 0)

    def test_the_anchors_it_trusts_are_all_still_there(self):
        self.assertEqual(gate._assert_anchors(), [])


class TheRootVersionRouteIsSeen(unittest.TestCase):
    def test_both_uis_call_it_and_the_root_api_serves_it_on_get(self):
        surface = next(s for s in gate.SURFACES if s.name == 'version')
        calls = gate.ui_calls(surface.ui_prefix, surface.ui_dirs, surface.bare_is_route)
        self.assertEqual(set(calls), {'/api/version'})
        where = gate.ui_calls(surface.ui_prefix, (gate.OPS_UI_DIR,), True)
        self.assertIn('apps/control-panel/src/auth/authClient.ts', where['/api/version'])
        self.assertIn(('GET', '/api/version'), gate.routes(surface.files, surface.prefix))


class AttachmentsAreServed(unittest.TestCase):
    """An attachment is sent on the chat stream POST and read back from the serve route.
    Against the real route table, not a stub."""

    def test_the_chat_post_and_the_attachment_serve_route_exist(self):
        served = gate.routes(gate.DJANGO_ROUTES, '/api/devtools')
        for route in (
            ('POST', '/api/devtools/chat/stream'),
            ('GET', '/api/devtools/attachments/*'),
        ):
            with self.subTest(route=route):
                self.assertIn(route, served)


if __name__ == '__main__':
    unittest.main()
