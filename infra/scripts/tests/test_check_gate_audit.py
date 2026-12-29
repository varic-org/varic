"""The audit must recognise a gate that exists — and still refuse one that does not.

Run: python3 -m unittest discover -s infra/scripts -p 'test_check_*.py'

WHY THIS FILE EXISTS. R80's gate is `apps/desktop/test/ota.test.js`, which preflight runs via
`cd apps/desktop && npm test` → `node --test test/*.test.js`. The audit understood neither half:
`TEST_LINK_RE` demands a `::test_method` suffix that a `node:test` file cannot have, and
`preflight_runs` looks for the file BY NAME in preflight.sh, where a glob-driven suite never
appears. So the moment a human blessed R80 — a requirement with 27 passing tests, executed by the
gate — `--strict` went red and told them to wire in a test that was already wired in.

That is the worst failure mode this script has. A gate that punishes blessing teaches people to
stop blessing, and 53 of 79 shards are already unblessed. Both directions are pinned here: the
real link must be accepted, and every near-miss must still be rejected, because "accept more
things" is exactly how a checker quietly stops checking.
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gate_audit as gate  # noqa: E402


class WholeFileSuiteLink(unittest.TestCase):
    """`path/to/x.test.js` with no `::method` — the only shape a node:test suite can be named."""

    def test_the_real_R80_link_is_gated(self):
        ok, reason = gate.check_test('apps/desktop/test/ota.test.js')
        self.assertTrue(ok, f'R80s gate reads as ungated: {reason}')

    def test_a_missing_file_is_not_gated(self):
        ok, reason = gate.check_test('apps/desktop/test/does-not-exist.test.js')
        self.assertFalse(ok)
        self.assertIn('missing', reason)

    def test_a_file_that_declares_no_tests_is_not_gated(self):
        import tempfile

        d = os.path.join(gate.ROOT, 'apps', 'desktop', 'test')
        fd, path = tempfile.mkstemp(suffix='.test.js', dir=d)
        try:
            with os.fdopen(fd, 'w') as fh:
                fh.write('// a file that runs nothing\nconst x = 1\n')
            ok, reason = gate.check_test(os.path.relpath(path, gate.ROOT))
            self.assertFalse(ok, 'a suite with no tests must never count as a gate')
            self.assertIn('no tests declared', reason)
        finally:
            os.unlink(path)

    def test_a_source_file_is_still_malformed_not_gated(self):
        """The relaxation is scoped to `*.test.*` / `*.spec.*`. Pointing a shard at a source
        file must keep failing, or `test:` stops meaning anything."""
        for link in ('apps/desktop/lib/ota.js', 'package.json', 'apps/frontend/src/App.tsx'):
            ok, reason = gate.check_test(link)
            self.assertFalse(ok, link)
            self.assertIn('malformed', reason, link)

    def test_a_python_file_without_a_method_is_still_malformed(self):
        """Python links keep their stricter contract — a whole-module link hides which journey
        is actually covered, and the per-method checks (skip, empty body) depend on it."""
        ok, reason = gate.check_test('services/host_agent/tests/test_agent.py')
        self.assertFalse(ok)
        self.assertIn('malformed', reason)


class NpmTestResolution(unittest.TestCase):
    """`cd <dir> && npm test` resolved through that package's `scripts.test` globs."""

    def setUp(self):
        with open(gate.PREFLIGHT) as fh:
            self.preflight = fh.read()

    def test_a_file_the_suite_glob_matches_is_covered(self):
        self.assertTrue(gate.npm_test_covers(self.preflight, 'apps/desktop/test/ota.test.js'))

    def test_a_source_file_in_the_same_package_is_not_covered(self):
        self.assertFalse(gate.npm_test_covers(self.preflight, 'apps/desktop/lib/ota.js'))

    def test_a_file_in_another_package_is_not_covered(self):
        self.assertFalse(gate.npm_test_covers(self.preflight, 'apps/frontend/src/App.tsx'))

    def test_a_narrowed_glob_stops_covering_the_file(self):
        """The property that makes this honest rather than a rubber stamp: if someone narrows
        the suite so the file is no longer run, the shard must stop reading as gated."""
        fake_preflight = 'run x bash -c "cd \'$ROOT/apps/desktop\' && npm test"\n'
        pkg = os.path.join(gate.ROOT, 'apps', 'desktop', 'package.json')
        with open(pkg) as fh:
            original = fh.read()
        narrowed = json.loads(original)
        narrowed['scripts']['test'] = 'node --test test/spawnargs.test.js'
        try:
            with open(pkg, 'w') as fh:
                json.dump(narrowed, fh, indent=2)
            self.assertFalse(
                gate.npm_test_covers(fake_preflight, 'apps/desktop/test/ota.test.js'),
                'a glob that no longer includes the file must not read as gated',
            )
        finally:
            with open(pkg, 'w') as fh:  # byte-identical restore, not a re-serialisation
                fh.write(original)

    def test_no_preflight_reference_means_not_covered(self):
        self.assertFalse(gate.npm_test_covers('echo nothing\n', 'apps/desktop/test/ota.test.js'))


class E2ESmokeResolution(unittest.TestCase):
    """A Playwright spec is gated by preflight's `--grep @smoke` run, when every test in it is
    tagged for that run."""

    RUN_NOW = 'e2e/specs/agents-run-now.spec.ts'

    def test_a_spec_whose_every_test_is_smoke_is_gated(self):
        ok, reason = gate.check_test(self.RUN_NOW)
        self.assertTrue(ok, reason)

    def test_a_spec_with_a_test_outside_the_smoke_run_is_not(self):
        ok, _ = gate.check_test('e2e/specs/agents-manage.spec.ts')
        self.assertFalse(ok)

    def test_a_smoke_run_named_only_in_a_comment_does_not_count(self):
        line = 'npx playwright test -c "$ROOT/e2e/playwright.config.ts" --grep @smoke\n'
        self.assertTrue(gate.e2e_smoke_covers(line, self.RUN_NOW))
        self.assertFalse(gate.e2e_smoke_covers('# ' + line, self.RUN_NOW))


class PlaywrightExpectAsserts(unittest.TestCase):
    """A conformance test asserts with `self.expect(...)` and never says the word `assert`.

    The R80 failure above, one step later. The body check looked for the literal `assert`, so a
    Playwright test that asserts on every line read as asserting nothing, and the shard riding it
    went ROTTED — R166 and R169 both sat that way while their tests passed. The rejection
    direction is pinned too: widening what counts as an assertion is exactly how this check
    quietly stops checking.
    """

    REAL_LINK = (
        'infra/scripts/journeys/test_browser_workflow_contracts.py'
        '::TestAStepSaysWhatItReturns::test_the_declared_fields_are_listed_with_their_types'
    )

    def test_an_expect_only_body_is_not_called_empty(self):
        ok, reason = gate.check_test(self.REAL_LINK)
        self.assertNotIn(
            'asserts nothing', reason or '', 'expect(...).to_be_visible() IS an assertion'
        )

    def test_a_signature_wrapped_over_lines_still_reaches_its_body(self):
        # ruff wraps a long name as `def x(\n    self,\n):` — the `):` sits at the def's indent
        ok, reason = gate.check_test(
            'infra/scripts/tests/test_selfhost_release.py::Release::'
            'test_a_first_install_over_an_earlier_installs_database_volume_stops_before_touching_it'
        )
        self.assertNotIn('asserts nothing', reason or '')

    def test_a_body_that_really_asserts_nothing_is_still_refused(self):
        import tempfile

        d = os.path.join(gate.ROOT, 'services', 'host_agent', 'tests')
        fd, path = tempfile.mkstemp(suffix='.py', dir=d)
        try:
            with os.fdopen(fd, 'w') as fh:
                fh.write(
                    'class T:\n    def test_it_only_clicks(self):\n        self.page.click()\n'
                )
            link = os.path.relpath(path, gate.ROOT) + '::T::test_it_only_clicks'
            ok, reason = gate.check_test(link)
            self.assertFalse(ok, 'a body with no assertion of any kind must never gate')
            self.assertIn('asserts nothing', reason)
        finally:
            os.unlink(path)


if __name__ == '__main__':
    unittest.main()
