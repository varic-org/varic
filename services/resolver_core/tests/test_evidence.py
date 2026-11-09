"""DETERMINISTIC TIER — the evidence classifier. NO MODEL IS INVOLVED, by design.

This is the one deterministic suite that tests a DECISION rather than plumbing: `classify`
is pure, so the whole band system (plan OQ-1) is verifiable without a model. What it still
cannot tell you is whether the agent's answer was right — only what band that answer is
allowed to be applied in.

The negative cases are the point (R7: verify the metric can detect a failure you already
know about). A classifier that returns A for everything would pass a suite of A-cases; the
tests below assert the DOWNGRADES and the refusals.

Run: PYTHONPATH=services python -m unittest resolver_core.tests.test_evidence
"""

import os
import re
import shutil
import tempfile
import unittest

from resolver_core import evidence as ev
from resolver_core import fixture_packets as fx
from resolver_core.fake_hosts import FakeRepo
from resolver_core.packet import parse_packet
from resolver_core.repo_fs import MAX_FILE_BYTES, LocalRepoTools

TSX = 'src/components/billing/PlanCard.tsx'


def assess(body, files, repo=None):
    packet = parse_packet(body)
    entry = packet.active_entries()[0]
    targets = packet.entry_targets(entry)
    signals = ev.gather_signals(entry, targets, repo if repo is not None else FakeRepo(files))
    return ev.classify(entry, targets, signals), signals


class HalfBlindRepo(FakeRepo):
    """A repo whose grep silently skips files it cannot read — the shape `LocalRepoTools`
    has whenever a source file is over the byte cap or will not open."""

    def __init__(self, files: dict, missed):
        super().__init__(files)
        self.missed = list(missed)

    def unreadable_files(self, *, glob=None):
        selector = re.compile(glob) if glob else None
        return [p for p in self.missed if not selector or selector.search(p)]


class TestClassA(unittest.TestCase):
    def test_a_devtools_capture_with_a_readable_rule_is_exact(self):
        body = fx.packet(
            entries=[fx.entry(mode='devtools_capture', intent={'kind': 'css_diff'})],
            targets=[
                fx.target(
                    matched_rules=[
                        {
                            'sheet': 'https://app/x.css',
                            'readable': True,
                            'selector': '.plan-card',
                            'declarations': {'padding': '28px 22px'},
                        }
                    ]
                )
            ],
        )
        got, _ = assess(body, {TSX: 'export const PlanCard = () => null\n'})
        assert got.evidence_class == ev.CLASS_A
        assert got.action == 'apply_silently'

    def test_a_testid_that_occurs_exactly_once_is_exact(self):
        body = fx.packet(targets=[fx.target(identity={'attributes': {'data-testid': 'plan-card'}})])
        got, signals = assess(body, {TSX: 'data-testid="plan-card"\n'})
        assert signals.testid_hits == 1
        assert got.evidence_class == ev.CLASS_A

    def test_a_sourcemap_hint_that_exists_in_the_repo_is_exact(self):
        body = fx.packet(targets=[fx.target(identity={'framework': {'file': TSX, 'line': 41}})])
        got, _ = assess(body, {TSX: 'x\n'})
        assert got.evidence_class == ev.CLASS_A

    def test_a_sourcemap_hint_that_does_NOT_exist_is_not_exact(self):
        """The known failure this band must be able to detect: a hint from a stale build."""
        body = fx.packet(
            targets=[fx.target(identity={'framework': {'file': 'src/old/Gone.tsx', 'line': 1}})]
        )
        got, _ = assess(body, {TSX: 'x\n'})
        assert got.evidence_class != ev.CLASS_A


class TestClassB(unittest.TestCase):
    def test_a_unique_text_match_is_strong_and_carries_the_check_me_note(self):
        body = fx.packet(targets=[fx.target(text={'own': 'Team plan'})])
        got, signals = assess(body, {TSX: '<h3>Team plan</h3>\n'})
        assert signals.text_hits == 1
        assert got.evidence_class == ev.CLASS_B
        assert got.action == 'apply_with_note'

    def test_a_single_unambiguous_element_is_strong(self):
        body = fx.packet(targets=[fx.target(selectors={'css_stable': '[data-plan="team"]'})])
        got, _ = assess(body, {TSX: 'x\n'})
        assert got.evidence_class == ev.CLASS_B


class TestClassC(unittest.TestCase):
    def test_text_matching_in_more_than_one_place_is_weak(self):
        body = fx.packet(targets=[fx.target(text={'own': 'Team plan'})])
        files = {TSX: '<h3>Team plan</h3>\n', 'src/pages/Home.tsx': 'Team plan\n'}
        got, signals = assess(body, files)
        assert signals.text_hits == 2
        assert got.evidence_class == ev.CLASS_C
        assert got.must_ask

    def test_draw_ink_is_weak_even_when_the_element_is_unambiguous(self):
        body = fx.packet(
            entries=[fx.entry(mode='drawing', intent={'kind': 'ink'})],
            targets=[fx.target(identity={'attributes': {'data-testid': 'plan-card'}})],
        )
        got, _ = assess(body, {TSX: 'data-testid="plan-card"\n'})
        assert got.evidence_class == ev.CLASS_C, got.reasons

    def test_a_region_entry_with_no_targets_asks(self):
        body = fx.packet(entries=[fx.entry(mode='region', targets=[], intent={'kind': 'region'})])
        got, _ = assess(body, {TSX: 'x\n'})
        assert got.evidence_class == ev.CLASS_C
        assert got.action == 'ask'

    def test_an_ambiguous_testid_grants_nothing(self):
        body = fx.packet(targets=[fx.target(identity={'attributes': {'data-testid': 'card'}})])
        files = {TSX: 'data-testid="card"\n', 'src/a.tsx': 'data-testid="card"\n'}
        got, signals = assess(body, files)
        assert signals.testid_hits == 2
        assert got.evidence_class == ev.CLASS_C


class TestTheModelMayOnlyDowngrade(unittest.TestCase):
    def base(self):
        body = fx.packet(targets=[fx.target(identity={'attributes': {'data-testid': 'plan-card'}})])
        return assess(body, {TSX: 'data-testid="plan-card"\n'})[0]

    def test_a_model_report_of_C_downgrades_an_A(self):
        got = ev.apply_model_report(self.base(), 'C')
        assert got.evidence_class == ev.CLASS_C
        assert got.downgraded is True
        assert got.model_report == 'C'

    def test_a_model_report_of_A_can_never_upgrade_a_C(self):
        weak = ev.Assessment(evidence_class=ev.CLASS_C)
        got = ev.apply_model_report(weak, 'A')
        assert got.evidence_class == ev.CLASS_C
        assert got.downgraded is False

    def test_an_unparseable_self_report_is_ignored_not_trusted(self):
        got = ev.apply_model_report(self.base(), 'very confident')
        assert got.evidence_class == ev.CLASS_A
        assert got.downgraded is False
        # Logged verbatim rather than cleaned up: what the model claimed is the datum.
        assert got.model_report == 'very confident'

    def test_no_self_report_leaves_the_band_alone(self):
        got = ev.apply_model_report(self.base(), None)
        assert got.evidence_class == ev.CLASS_A

    def test_prose_that_merely_starts_with_a_band_letter_is_not_a_band(self):
        # The three that cost real changes: each begins with C or B, so reading the first
        # character alone turned an exact answer into "ask the human" and recorded the
        # reason as "model self-report downgraded the band to C".
        for prose in ('confident', 'certain', 'class B', 'C-level nav', 'Basically sure'):
            got = ev.apply_model_report(self.base(), prose)
            assert got.evidence_class == ev.CLASS_A, prose
            assert got.downgraded is False, prose
            assert got.model_report == prose, prose

    def test_a_letter_is_still_read_when_the_model_pads_it(self):
        for report in (' c ', 'b', 'C\n'):
            got = ev.apply_model_report(self.base(), report)
            assert got.downgraded is True, report


class TestClassifyIsPure(unittest.TestCase):
    def test_same_inputs_same_band_every_time(self):
        body = fx.packet(targets=[fx.target(text={'own': 'Team plan'})])
        packet = parse_packet(body)
        entry = packet.active_entries()[0]
        targets = packet.entry_targets(entry)
        signals = ev.RepoSignals(text_probe='Team plan', text_hits=1, target_count=1)
        bands = {ev.classify(entry, targets, signals).evidence_class for _ in range(25)}
        assert bands == {ev.CLASS_B}

    def test_a_repo_tool_that_explodes_costs_a_band_not_the_run(self):
        class Broken:
            def grep(self, *a, **k):
                raise RuntimeError('cage is down')

            def exists(self, path):
                raise RuntimeError('cage is down')

        body = fx.packet(targets=[fx.target(identity={'attributes': {'data-testid': 'plan-card'}})])
        packet = parse_packet(body)
        entry = packet.active_entries()[0]
        targets = packet.entry_targets(entry)
        signals = ev.gather_signals(entry, targets, Broken())
        assert signals.testid_hits == 0
        assert ev.classify(entry, targets, signals).evidence_class != ev.CLASS_A


class TestAnIncompleteViewCannotGrantExactEvidence(unittest.TestCase):
    """R7 in miniature: a probe that cannot see part of the repo must not report a confident
    number about the whole of it.

    Class A is the band that means "apply without asking", so the one input that must never
    be optimistic is a count. A test-id that occurs once in a small file and again in a
    600 KiB one counts as 1 and bands A — and the change lands silently in the wrong place.
    """

    def a_testid_packet(self):
        return fx.packet(targets=[fx.target(identity={'attributes': {'data-testid': 'plan-card'}})])

    def test_a_unique_testid_is_not_exact_when_the_probe_was_half_blind(self):
        repo = HalfBlindRepo({TSX: 'data-testid="plan-card"\n'}, ['src/vendor/bundle.js'])
        got, signals = assess(self.a_testid_packet(), {}, repo)
        assert signals.testid_hits == 1
        assert signals.blind_spot, signals.to_dict()
        assert got.evidence_class != ev.CLASS_A, got.reasons

    def test_a_unique_text_match_is_not_strong_when_the_probe_was_half_blind(self):
        body = fx.packet(targets=[fx.target(text={'own': 'Team plan'})])
        repo = HalfBlindRepo({TSX: '<h3>Team plan</h3>\n'}, ['src/vendor/bundle.js'])
        got, signals = assess(body, {}, repo)
        assert signals.text_hits == 1
        assert got.evidence_class == ev.CLASS_C, got.reasons

    def test_a_whole_view_still_grants_exactly_what_it_did_before(self):
        repo = HalfBlindRepo({TSX: 'data-testid="plan-card"\n'}, [])
        got, signals = assess(self.a_testid_packet(), {}, repo)
        assert signals.blind_spot == ''
        assert got.evidence_class == ev.CLASS_A

    def test_a_blind_spot_outside_the_source_glob_costs_nothing(self):
        # grep never looked in a .md file anyway, so not reading one is not a hole in the view.
        repo = HalfBlindRepo({TSX: 'data-testid="plan-card"\n'}, ['CHANGELOG.md'])
        got, signals = assess(self.a_testid_packet(), {}, repo)
        assert signals.blind_spot == ''
        assert got.evidence_class == ev.CLASS_A

    def test_evidence_that_never_used_the_grep_view_survives_a_blind_spot(self):
        # The degrade is SCOPED to the claims that rested on the hole. A readable authored
        # rule is read off the capture, not counted over the repo, so it is still exact.
        body = fx.packet(
            entries=[fx.entry(mode='devtools_capture', intent={'kind': 'css_diff'})],
            targets=[
                fx.target(
                    matched_rules=[
                        {
                            'sheet': 'https://app/x.css',
                            'readable': True,
                            'selector': '.plan-card',
                            'declarations': {'padding': '28px 22px'},
                        }
                    ]
                )
            ],
        )
        repo = HalfBlindRepo({TSX: 'x\n'}, ['src/vendor/bundle.js'])
        got, _ = assess(body, {}, repo)
        assert got.evidence_class == ev.CLASS_A, got.reasons

    def test_a_probe_that_cannot_say_what_it_missed_is_not_taken_as_complete(self):
        class Cagey(FakeRepo):
            def unreadable_files(self, *, glob=None):
                raise RuntimeError('the mirror is not mounted')

        repo = Cagey({TSX: 'data-testid="plan-card"\n'})
        got, signals = assess(self.a_testid_packet(), {}, repo)
        assert signals.blind_spot, 'silence about completeness is not evidence of it'
        assert got.evidence_class != ev.CLASS_A

    def test_a_host_with_no_notion_of_a_blind_spot_behaves_exactly_as_before(self):
        got, signals = assess(self.a_testid_packet(), {TSX: 'data-testid="plan-card"\n'})
        assert signals.blind_spot == ''
        assert got.evidence_class == ev.CLASS_A

    def test_a_blind_spot_never_RAISES_a_band(self):
        body = fx.packet(
            entries=[fx.entry(mode='drawing', intent={'kind': 'ink'})],
            targets=[fx.target(identity={'attributes': {'data-testid': 'plan-card'}})],
        )
        repo = HalfBlindRepo({TSX: 'data-testid="plan-card"\n'}, ['src/vendor/bundle.js'])
        got, _ = assess(body, {}, repo)
        assert got.evidence_class == ev.CLASS_C, got.reasons


class TestTheRealFilesystemProbe(unittest.TestCase):
    """The defect END TO END, over `LocalRepoTools` rather than a fake.

    Everything above this line is a fake repo agreeing with the classifier about what it
    could not see. This one builds the actual failure on disk — a test-id in a small file
    and again in a file over the byte cap — and asserts the band that comes out.
    """

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def write(self, rel: str, text: str) -> None:
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)

    def assess_root(self):
        body = fx.packet(targets=[fx.target(identity={'attributes': {'data-testid': 'plan-card'}})])
        return assess(body, {}, LocalRepoTools(self.root))

    def test_a_second_hit_hiding_in_an_oversized_file_costs_the_silent_apply(self):
        self.write(TSX, 'data-testid="plan-card"\n')
        self.write('src/vendor/legacy.tsx', 'data-testid="plan-card"\n' + 'x' * MAX_FILE_BYTES)
        got, signals = self.assess_root()
        # The count still under-reports — the cap is real and stays — but it is no longer
        # read as an occurrence count, which is the difference between asking and not.
        assert signals.testid_hits == 1
        assert 'src/vendor/legacy.tsx' in signals.blind_spot
        assert got.evidence_class != ev.CLASS_A, got.reasons
        assert got.action != 'apply_silently'

    def test_a_repo_the_probe_can_read_whole_still_bands_exact(self):
        self.write(TSX, 'data-testid="plan-card"\n')
        self.write('src/vendor/legacy.tsx', 'nothing to see\n')
        got, signals = self.assess_root()
        assert signals.blind_spot == ''
        assert got.evidence_class == ev.CLASS_A


if __name__ == '__main__':
    unittest.main()


class SourceGlobTests(unittest.TestCase):
    """Prose is not a rival location for a UI element."""

    def test_plain_markdown_is_not_source(self):
        # A README that quotes the product's own copy must not make that copy ambiguous.
        self.assertIsNone(re.search(ev.SOURCE_GLOB, 'PRODUCT_VISION.md'))
        self.assertIsNone(re.search(ev.SOURCE_GLOB, 'docs/README.md'))

    def test_mdx_IS_source(self):
        # MDX renders JSX, so a string in one really is another place the element could live.
        self.assertIsNotNone(re.search(ev.SOURCE_GLOB, 'src/pages/about.mdx'))

    def test_the_formats_that_render_ui_are_all_still_source(self):
        for name in (
            'a.tsx',
            'a.ts',
            'a.jsx',
            'a.js',
            'a.vue',
            'a.svelte',
            'a.html',
            'a.py',
            'a.astro',
        ):
            self.assertIsNotNone(re.search(ev.SOURCE_GLOB, name), name)
