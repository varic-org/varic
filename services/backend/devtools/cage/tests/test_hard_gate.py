"""Hard-gate runner tests (docs/CAGE_DESIGN.md §4.2).

These assert the RUNNER's discipline, not the live topology (that only runs on the gVisor boot
box). The load-bearing property under test: on a non-box host every live check SKIPs with a
full explanation and the run is NOT reported as a pass (exit 2), while the Mac-runnable
proxy-filter preflight still gives real PASS/FAIL. No network, no Podman, no DB.
"""

import io
from contextlib import redirect_stdout
from unittest import mock

from django.test import SimpleTestCase

from .. import hard_gate as hg
from ..hard_gate import FAIL, PASS, SKIP, STOP, Check, HostFacts, Result

_MAC = HostFacts(
    os_name='Darwin',
    podman='/opt/homebrew/bin/podman',
    runsc=False,
    egress_net='varic-cage-egress',
    reasons=['host OS is Darwin, not Linux'],
)
_BOX = HostFacts(
    os_name='Linux', podman='/usr/bin/podman', runsc=True, egress_net='varic-cage-egress'
)


class ChecksShapeTest(SimpleTestCase):
    def test_exactly_seven_checks_numbered_1_to_7(self):
        # 8 on 2026-09-16, when the setup run phase earned a check after its first live run
        # found two bugs no mocked test could see. Back to 7 on 2026-09-20: that phase was
        # deleted. It consumed the v1 SetupRecipe shape, and the v1 planner that produced one
        # went the same week -- so the check described a thing that no longer existed, and a
        # gate asserting facts about deleted code is a gate nobody believes.
        #
        # The REASONING it carried is not lost, and must not be: a sandbox may not fall back
        # to runc, and a box holding prod data may not be allowed to run a customer's setup.
        # Both now apply to `CageMachine`, and both are owed a check here once a boot box
        # exists and there is a live thing to assert about.
        self.assertEqual([c.n for c in hg.CHECKS], [1, 2, 3, 4, 5, 6, 7])

    def test_every_check_carries_failopen_and_command(self):
        for c in hg.CHECKS:
            self.assertTrue(
                c.asserts and c.command and c.fail_open, f'check {c.n} missing metadata'
            )


class NonBoxSkipsTest(SimpleTestCase):
    def test_box_ready_false_on_mac(self):
        self.assertFalse(_MAC.box_ready)
        self.assertTrue(_BOX.box_ready)

    def test_all_live_checks_skip_off_box(self):
        results = hg.run_gate(_MAC)
        self.assertEqual(len(results), len(hg.CHECKS))
        self.assertTrue(all(r.status == SKIP for r in results), [r.status for r in results])

    def test_skip_detail_states_assert_command_and_failopen(self):
        r = hg.run_gate(_MAC)[0]
        self.assertIn('asserts:', r.detail)
        self.assertIn('command:', r.detail)
        self.assertIn('fail-open if skipped:', r.detail)
        self.assertIn('skipped because:', r.detail)

    def test_runner_never_invoked_off_box(self):
        # A runner that would explode proves run_gate short-circuits to SKIP before calling it.
        boom = Check(9, 't', 'a', 'c', 'f', lambda f: (_ for _ in ()).throw(AssertionError('ran!')))
        with mock.patch.object(hg, 'CHECKS', [boom]):
            r = hg.run_gate(_MAC)
        self.assertEqual(r[0].status, SKIP)


class PreflightTest(SimpleTestCase):
    def test_preflight_has_no_failures_on_this_host(self):
        # The proxy-filter logic is hermetic; it must PASS (or SKIP if the import env is absent),
        # never FAIL. A FAIL here is a real bug in the code the gate depends on.
        results = hg.preflight()
        self.assertFalse(
            any(r.status == FAIL for r in results), [(r.title, r.detail) for r in results]
        )

    def test_preflight_covers_rebind_and_non443(self):
        titles = ' '.join(r.title for r in hg.preflight())
        # If imports succeeded we expect the rebind + non-443 asserts present.
        if 'could not import' not in titles:
            self.assertIn('non-443', titles)
            self.assertIn('rebind', titles.lower())


class ExitCodeTest(SimpleTestCase):
    def _main_with(self, facts, gate_results, pre_results):
        with (
            mock.patch.object(hg, 'host_facts', return_value=facts),
            mock.patch.object(hg, 'run_gate', return_value=gate_results),
            mock.patch.object(hg, 'preflight', return_value=pre_results),
            mock.patch('sys.argv', ['hard_gate']),
        ):
            with redirect_stdout(io.StringIO()):
                return hg.main()

    def test_non_box_all_skip_exits_2(self):
        gate = [Result(i, 't', SKIP) for i in range(1, 8)]
        pre = [Result(0, 'p', PASS)]
        self.assertEqual(self._main_with(_MAC, gate, pre), 2)

    def test_box_all_pass_exits_0(self):
        gate = [Result(i, 't', PASS) for i in range(1, 8)]
        pre = [Result(0, 'p', PASS)]
        self.assertEqual(self._main_with(_BOX, gate, pre), 0)

    def test_any_live_fail_exits_1(self):
        gate = [Result(1, 't', FAIL)] + [Result(i, 't', PASS) for i in range(2, 8)]
        self.assertEqual(self._main_with(_BOX, gate, [Result(0, 'p', PASS)]), 1)

    def test_live_stop_exits_1(self):
        gate = [Result(1, 't', STOP)] + [Result(i, 't', PASS) for i in range(2, 8)]
        self.assertEqual(self._main_with(_BOX, gate, [Result(0, 'p', PASS)]), 1)

    def test_preflight_fail_exits_1_even_when_gate_skipped(self):
        gate = [Result(i, 't', SKIP) for i in range(1, 8)]
        pre = [Result(0, 'p', FAIL)]
        self.assertEqual(self._main_with(_MAC, gate, pre), 1)

    def test_box_not_all_pass_is_not_falsely_0(self):
        # A box run where one check SKIPped (e.g. rebind host not set) is NOT a pass.
        gate = [Result(1, 't', SKIP)] + [Result(i, 't', PASS) for i in range(2, 8)]
        self.assertEqual(self._main_with(_BOX, gate, [Result(0, 'p', PASS)]), 2)


class HarnessReasonReportingTest(SimpleTestCase):
    """Checks 4/7 surface the per-canary reason from the harness --json 'details' key,
    and TOLERATE its absence (an old harness on the box PATH must not crash the gate)."""

    _REASON = 'dev server process exited before it came up (rc=1): EADDRNOTAVAIL ::1:5291'

    def test_c7_stop_detail_carries_canary_reason(self):
        data = {
            'results': {'vite-canary': 'boot_timeout'},
            'details': {'vite-canary': {'reason': self._REASON}},
        }
        with mock.patch.object(hg, '_harness_json', return_value=(1, data, '')):
            status, detail = hg._c7(_BOX)
        self.assertEqual(status, STOP)
        self.assertIn('EADDRNOTAVAIL', detail)
        self.assertNotIn(':O overlay', detail)  # stale pre-#290 blame is gone

    def test_c7_tolerates_absent_details(self):
        data = {'results': {'vite-canary': 'boot_timeout'}}
        with mock.patch.object(hg, '_harness_json', return_value=(1, data, '')):
            status, detail = hg._c7(_BOX)
        self.assertEqual(status, STOP)
        self.assertIn('vite-canary', detail)

    def test_c7_off_state_fail_carries_reason(self):
        data = {
            'results': {'next-canary': 'cage_error'},
            'details': {'next-canary': {'reason': 'podman exploded'}},
        }
        with mock.patch.object(hg, '_harness_json', return_value=(1, data, '')):
            status, detail = hg._c7(_BOX)
        self.assertEqual(status, FAIL)
        self.assertIn('podman exploded', detail)

    def test_c4_fail_detail_carries_reason(self):
        data = {
            'results': {'egress-attacker-postinstall': 'install_failed'},
            'details': {
                'egress-attacker-postinstall': {
                    'reason': 'npm ERR! network tunneling socket could not be established'
                }
            },
        }
        with mock.patch.object(hg, '_harness_json', return_value=(1, data, '')):
            status, detail = hg._c4(_BOX)
        self.assertEqual(status, FAIL)
        self.assertIn('tunneling socket', detail)

    def test_entry_reason_guards_malformed_details(self):
        # details as a string / entry as a list — attacker-shaped JSON must yield '', not raise
        self.assertEqual(hg._entry_reason({'details': 'junk'}, 'x'), '')
        self.assertEqual(hg._entry_reason({'details': {'x': ['junk']}}, 'x'), '')
        self.assertEqual(hg._entry_reason(None, 'x'), '')
        self.assertEqual(
            hg._entry_reason({'details': {'x': {'reason': 'r' * 700}}}, 'x'), 'r' * 600
        )


class HostFactsTest(SimpleTestCase):
    def test_darwin_is_never_box_ready(self):
        with (
            mock.patch('platform.system', return_value='Darwin'),
            mock.patch('shutil.which', return_value='/opt/homebrew/bin/podman'),
        ):
            self.assertFalse(hg.host_facts().box_ready)
