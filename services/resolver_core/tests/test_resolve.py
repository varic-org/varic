"""DETERMINISTIC TIER — the loop, with a SCRIPTED FAKE MODEL.

READ THE WARNING IN `fake_hosts.py`. Every assertion below is about PLUMBING: that a tool
call reaches the repo and its output comes back, that candidates survive a change of mind,
that a refusal and an exhausted budget both produce a typed verdict, that the band is not
taken from what the model said about itself. None of it is evidence that the resolver finds
the right code — the component that would decide that has been replaced by a list.

The evidence tier is `test_real_model.py`.

Run: PYTHONPATH=services python -m unittest resolver_core.tests.test_resolve
"""

import unittest

from resolver_core import evidence as ev
from resolver_core import fixture_packets as fx
from resolver_core.fake_hosts import BrokenShots, DictShots, FakeRepo, ListSink, ScriptedModel
from resolver_core.packet import parse_packet
from resolver_core.resolve import resolve_entry, resolve_packet
from resolver_core.verdict import CALL_SITE, DEFINITION, UNKNOWN_KIND, ResolutionVerdict

TSX = 'src/components/billing/PlanCard.tsx'
PAGE = 'src/pages/Pricing.tsx'
FILES = {
    TSX: 'export function PlanCard() {\n  return <div data-testid="plan-card" />\n}\n',
    PAGE: 'import { PlanCard } from "../components/billing/PlanCard"\n<PlanCard plan="team" />\n',
}


def run(script, *, body=None, files=None, max_steps=12, sink=None, shots=None):
    packet = parse_packet(body or fx.packet())
    entry = packet.active_entries()[0]
    repo = FakeRepo(FILES if files is None else files)
    model = ScriptedModel(script)
    got = resolve_entry(
        packet, entry, repo=repo, model=model, sink=sink, max_steps=max_steps, shots=shots
    )
    return got, repo, model


class TestTheAgentGetsToolsNotAHandout(unittest.TestCase):
    def test_the_opening_brief_names_no_repo_file(self):
        _, _, model = run([('refuse', {'reason': 'x'})])
        brief = model.transcripts[0][0].text
        assert TSX not in brief and PAGE not in brief
        assert '/pricing' in brief and 'ROUTE' in brief

    def test_the_system_prompt_makes_definition_vs_call_site_load_bearing(self):
        _, _, model = run([('refuse', {'reason': 'x'})])
        system = model.systems[0].lower()
        assert 'definition' in system and 'call site' in system

    def test_a_grep_reaches_the_repo_and_its_output_comes_back(self):
        _, repo, model = run(
            [('grep', {'pattern': 'PlanCard', 'glob': r'\.tsx$'}), ('refuse', {'reason': 'x'})]
        )
        assert ('grep', 'PlanCard', r'\.tsx$') in repo.calls
        results = [t for t in model.transcripts[-1] if t.role == 'tool']
        assert any(TSX in t.tool_result for t in results)

    def test_an_unknown_tool_is_an_error_message_not_a_crash(self):
        got, _, model = run([('teleport', {}), ('refuse', {'reason': 'gave up'})])
        results = [t.tool_result for t in model.transcripts[-1] if t.role == 'tool']
        assert any('no tool named' in r for r in results)
        assert got.verdict.refused is True

    def test_a_bad_regex_comes_back_as_a_message(self):
        _, _, model = run([('grep', {'pattern': '('}), ('refuse', {'reason': 'x'})])
        results = [t.tool_result for t in model.transcripts[-1] if t.role == 'tool']
        assert any(r.startswith('ERROR:') for r in results)


class TestBacktracking(unittest.TestCase):
    def test_candidates_walked_away_from_are_kept_in_the_verdict(self):
        got, _, _ = run(
            [
                (
                    'record_candidate',
                    {'path': TSX, 'line': 1, 'kind': 'definition', 'why': 'first'},
                ),
                ('grep', {'pattern': 'PlanCard'}),
                (
                    'record_candidate',
                    {'path': PAGE, 'line': 2, 'kind': 'call_site', 'why': 'better'},
                ),
                (
                    'answer',
                    {'path': PAGE, 'line': 2, 'kind': 'call_site', 'why': 'the /pricing use'},
                ),
            ]
        )
        paths = [c.location.path for c in got.verdict.candidates]
        assert TSX in paths and PAGE in paths
        assert got.verdict.chosen.path == PAGE
        assert got.verdict.chosen.kind == CALL_SITE
        chosen = [c for c in got.verdict.candidates if c.chosen]
        assert chosen and all(c.location.path == PAGE for c in chosen)

    def test_an_answer_naming_a_file_that_does_not_exist_is_rejected_and_the_loop_goes_on(self):
        got, _, _ = run(
            [
                ('answer', {'path': 'src/imaginary/Ghost.tsx', 'line': 3, 'kind': 'definition'}),
                ('answer', {'path': TSX, 'line': 2, 'kind': 'definition', 'why': 'real'}),
            ]
        )
        assert got.verdict.refused is False
        assert got.verdict.chosen.path == TSX
        assert got.verdict.steps == 2


class TestEveryOutcomeIsATypedVerdict(unittest.TestCase):
    def test_a_refusal_is_a_verdict_that_asks(self):
        got, _, _ = run([('refuse', {'reason': 'two identical cards, cannot tell which'})])
        assert isinstance(got.verdict, ResolutionVerdict)
        assert got.verdict.refused is True
        assert got.verdict.question_asked is True
        assert got.needs_question is True
        assert got.applies is False
        assert 'identical cards' in got.verdict.refusal_reason

    def test_an_exhausted_budget_refuses_rather_than_returning_nothing(self):
        got, _, _ = run([('grep', {'pattern': 'x'})] * 6, max_steps=3)
        assert got.verdict.steps == 3
        assert got.verdict.refused is True
        assert 'budget' in got.verdict.refusal_reason

    def test_a_turn_with_no_tool_call_is_nudged_not_fatal(self):
        got, _, model = run(
            ['I think it is probably the PlanCard component.', ('refuse', {'reason': 'x'})]
        )
        nudges = [t.text for t in model.transcripts[-1] if t.role == 'user']
        assert any('No tool call' in n for n in nudges)
        assert got.verdict.steps == 2

    def test_the_verdict_is_json_ready_and_carries_the_unknown_outcome_slots(self):
        got, _, _ = run([('answer', {'path': TSX, 'line': 2, 'kind': 'definition'})])
        blob = got.verdict.to_dict()
        assert blob['packet_id'] == 'b_001' and blob['route'] == '/pricing'
        assert blob['chosen']['path'] == TSX
        assert blob['human_agreed'] is None and blob['pr_merged'] is None
        assert blob['tool_calls'] == ['answer']
        assert blob['signals']['target_count'] == 1

    def test_the_sink_gets_every_verdict(self):
        sink = ListSink()
        run([('refuse', {'reason': 'x'})], sink=sink)
        assert len(sink.verdicts) == 1


class TestTheBandIsNotTheModelsToSet(unittest.TestCase):
    def strong_body(self):
        return fx.packet(targets=[fx.target(identity={'attributes': {'data-testid': 'plan-card'}})])

    def test_an_exact_packet_answered_confidently_applies_silently(self):
        got, _, _ = run(
            [('answer', {'path': TSX, 'line': 2, 'kind': 'definition', 'confidence': 'A'})],
            body=self.strong_body(),
        )
        assert got.verdict.evidence_class == ev.CLASS_A
        assert got.verdict.band_action == 'apply_silently'
        assert got.applies is True

    def test_a_confident_model_on_ink_still_only_gets_to_ask(self):
        body = fx.packet(
            entries=[fx.entry(mode='drawing', intent={'kind': 'ink'})],
            targets=[fx.target(identity={'attributes': {'data-testid': 'plan-card'}})],
        )
        got, _, _ = run(
            [('answer', {'path': TSX, 'line': 2, 'kind': 'definition', 'confidence': 'A'})],
            body=body,
        )
        assert got.verdict.evidence_class == ev.CLASS_C
        assert got.verdict.band_action == 'ask'
        assert got.needs_question is True

    def test_a_cautious_model_downgrades_its_own_exact_packet(self):
        got, _, _ = run(
            [('answer', {'path': TSX, 'line': 2, 'kind': 'definition', 'confidence': 'C'})],
            body=self.strong_body(),
        )
        assert got.verdict.evidence_class == ev.CLASS_C
        assert got.verdict.model_downgraded is True

    def test_an_answer_that_cannot_say_definition_or_call_site_loses_its_silent_apply(self):
        got, _, _ = run(
            [('answer', {'path': TSX, 'line': 2, 'kind': 'somewhere in there'})],
            body=self.strong_body(),
        )
        assert got.verdict.chosen.kind == UNKNOWN_KIND
        assert got.verdict.evidence_class == ev.CLASS_C
        assert any('definition or the call site' in r for r in got.verdict.evidence_reasons)


class TestPacketLevel(unittest.TestCase):
    def test_every_active_mark_is_resolved_and_a_superseded_one_is_not(self):
        body = fx.packet(
            entries=[fx.entry('e_1'), fx.entry('e_2', supersedes='e_1'), fx.entry('e_3')]
        )
        packet = parse_packet(body)
        sink = ListSink()
        out = resolve_packet(
            packet,
            repo=FakeRepo(FILES),
            model=ScriptedModel([('refuse', {'reason': 'x'})] * 10),
            sink=sink,
        )
        assert [r.verdict.entry_id for r in out] == ['e_2', 'e_3']
        assert len(sink.verdicts) == 2

    def test_one_mark_refusing_does_not_stop_the_next(self):
        body = fx.packet(entries=[fx.entry('e_1'), fx.entry('e_2')])
        packet = parse_packet(body)
        model = ScriptedModel(
            [('refuse', {'reason': 'no'}), ('answer', {'path': TSX, 'line': 1, 'kind': DEFINITION})]
        )
        out = resolve_packet(packet, repo=FakeRepo(FILES), model=model)
        assert out[0].verdict.refused is True
        assert out[1].verdict.refused is False


PIXELS = b'RIFF____WEBPfake-but-opaque-to-the-loop'


def marked_with_crop(asset_id='as_1', delivery='pending_upload', **over):
    """A packet whose one mark declares a screenshot. `pending_upload` is the DEFAULT here
    on purpose: that is what a real stored packet says even for a crop that arrived, and a
    fixture that used 'delivered' would test a state the server never actually holds."""
    image = {'available': True, 'asset_id': asset_id, 'delivery': delivery, **over}
    return fx.packet(entries=[fx.entry(intent={'kind': 'region', 'image': image})])


class TestTheDesignerSScreenshotOpensTheConversation(unittest.TestCase):
    """The picture is the first thing a human looks at, and until this existed the agent
    never saw one. These prove it REACHES the model, not that it helps — only
    `test_real_model.py` can say that."""

    def test_the_crop_rides_the_opening_turn(self):
        shots = DictShots({'as_1': PIXELS})
        _, _, model = run([('refuse', {'reason': 'x'})], body=marked_with_crop(), shots=shots)
        opening = model.transcripts[0][0]
        assert [s.asset_id for s in opening.images] == ['as_1']
        assert opening.images[0].data == PIXELS

    def test_a_pending_flag_does_not_hide_a_crop_that_actually_arrived(self):
        # THE BUG THIS SEAM EXISTS FOR. The client flips `delivery` on its own copy after
        # the upload; the packet on the server was submitted first and is never rewritten,
        # so a delivered crop reads as pending forever. The store is asked regardless.
        shots = DictShots({'as_1': PIXELS})
        _, _, model = run(
            [('refuse', {'reason': 'x'})],
            body=marked_with_crop(delivery='pending_upload'),
            shots=shots,
        )
        assert shots.asked == ['as_1']
        assert len(model.transcripts[0][0].images) == 1

    def test_the_brief_says_a_picture_is_attached_and_stops_contradicting_itself(self):
        shots = DictShots({'as_1': PIXELS})
        _, _, model = run([('refuse', {'reason': 'x'})], body=marked_with_crop(), shots=shots)
        brief = model.transcripts[0][0].text
        assert 'SCREENSHOT' in brief
        # The old "treat it as ABSENT" line must NOT also be present — the intent JSON in
        # the same message still says pending, and two contradictory statements about the
        # same picture is worse than either one alone.
        assert 'ABSENT' not in brief

    def test_a_crop_that_never_landed_is_still_declared_absent(self):
        _, _, model = run(
            [('refuse', {'reason': 'x'})], body=marked_with_crop(), shots=DictShots({})
        )
        opening = model.transcripts[0][0]
        assert opening.images == ()
        assert 'ABSENT' in opening.text

    def test_no_store_at_all_is_the_loop_exactly_as_it_was(self):
        _, _, model = run([('refuse', {'reason': 'x'})], body=marked_with_crop(), shots=None)
        opening = model.transcripts[0][0]
        assert opening.images == ()
        assert 'ABSENT' in opening.text

    def test_a_store_that_blows_up_costs_the_mark_its_picture_and_nothing_else(self):
        got, _, model = run(
            [('answer', {'path': TSX, 'line': 2, 'kind': 'definition', 'why': 'found it'})],
            body=marked_with_crop(),
            shots=BrokenShots(),
        )
        assert model.transcripts[0][0].images == ()
        assert got.verdict.refused is False  # the mark still resolved

    def test_the_number_of_pictures_one_mark_may_carry_is_capped(self):
        # Every image is re-sent on every turn (the model seam is stateless), so the cap is
        # a spend ceiling. Three declared crops, two attached.
        targets = [
            fx.target('t_1', crop_asset_id='as_2'),
            fx.target('t_2', crop_asset_id='as_3'),
        ]
        body = fx.packet(
            targets=targets,
            entries=[
                fx.entry(
                    targets=['t_1', 't_2'],
                    intent={
                        'kind': 'region',
                        'image': {'available': True, 'asset_id': 'as_1', 'delivery': 'delivered'},
                    },
                )
            ],
        )
        shots = DictShots({'as_1': PIXELS, 'as_2': PIXELS, 'as_3': PIXELS})
        _, _, model = run([('refuse', {'reason': 'x'})], body=body, shots=shots)
        assert [s.asset_id for s in model.transcripts[0][0].images] == ['as_1', 'as_2']

    def test_the_picture_does_not_touch_the_band(self):
        # The whole safety argument: an image is evidence for the SEARCH, never for the
        # answer. The same mark, resolved the same way, must band identically either way.
        script = [('answer', {'path': TSX, 'line': 2, 'kind': 'definition', 'why': 'x'})]
        body = marked_with_crop()
        blind, _, _ = run(script, body=body, shots=None)
        seeing, _, _ = run(script, body=body, shots=DictShots({'as_1': PIXELS}))
        assert seeing.assessment.evidence_class == blind.assessment.evidence_class
        assert seeing.verdict.band_action == blind.verdict.band_action


class TestAMarkKnowsWhichPageItWasMadeOn(unittest.TestCase):
    """One build may cover several pages of one origin. The ROUTE is the single fact that
    pins which instance of a shared component was meant — the system prompt says so in as
    many words — so a mark carrying the wrong page is a confident edit to a page nobody was
    looking at, which is exactly the failure definition-vs-call-site exists to prevent."""

    def _brief(self, entry_page=None):
        marked = fx.entry()
        if entry_page is not None:
            marked['page'] = entry_page
        body = fx.packet(entries=[marked])
        _, _, model = run([('refuse', {'reason': 'x'})], body=body)
        return model.transcripts[0][0].text

    def test_the_marks_own_page_beats_the_envelopes(self):
        brief = self._brief(
            {'url': 'https://app.customer.com/demo', 'path': '/demo', 'title': 'Demo'}
        )
        assert 'ROUTE (this is what pins the instance): /demo' in brief
        assert 'https://app.customer.com/demo' in brief
        assert '/pricing' not in brief

    def test_a_mark_with_no_page_still_gets_the_envelopes(self):
        # Every packet from before this shipped, and any client that omits it.
        brief = self._brief(None)
        assert 'ROUTE (this is what pins the instance): /pricing' in brief

    def test_a_partial_page_falls_back_field_by_field(self):
        # A path but no url: take the path, keep the envelope's url rather than blanking it.
        brief = self._brief({'path': '/demo'})
        assert 'ROUTE (this is what pins the instance): /demo' in brief
        assert 'https://app.customer.com/pricing' in brief


class TestAShapeTheClientStoppedWritingStillResolves(unittest.TestCase):
    """`ExtensionBuild.packet` is stored VERBATIM and re-read whenever the build is reopened,
    so retiring a mark shape on the client does not retire it from the corpus.

    The shape here is Measure's `marquee` — a selectorless rectangle a hand dragged over
    pixels — which the extension stopped emitting on 2026-08-26 when the gesture moved to
    Draw as `inkMarks.RectMark`. Every build captured before that date still carries it.

    NOTHING IN THE READ PATH BRANCHES ON A MARK KIND TODAY, which is exactly why this is
    worth pinning: the tolerance is accidental rather than designed, one whitelist away from
    silently dropping the mark, and the failure would surface only when a customer reopened
    an old build — long after the change that caused it.
    """

    def _stored_marquee_packet(self):
        # Byte-for-byte the intent the retired client wrote: kind `measure`, the mark inside
        # `marks[]`, no `selector` anywhere on it, and no `should_be` (nothing was stepped).
        #
        # `targets=[]` IS THE HALF THAT WAS MISSING, and without it this pin did not
        # reproduce the shape its own docstring describes. `fx.entry` defaults to
        # `['t_7']` — a fully-selectored element — and the call overrode only `mode` and
        # `intent`, so the default survived and the brief carried a css selector and a whole
        # ELEMENTS block. The retired client provably emitted none: the code removed in
        # 1122dd75 called `openPopover(mark, [])`, and `measureMode.captureOf([])` returns
        # `targets: []`. So the class-C forcing this exercised came from `classify`'s
        # `if not grants` branch and NEVER from `if not targets` (evidence.py) — the rule
        # that actually protects a real stored marquee. Swap in a target with a unique
        # test-id and the same shape bands class A and applies silently, with nothing here
        # to notice.
        return fx.packet(
            entries=[
                fx.entry(
                    mode='measure',
                    targets=[],
                    intent={
                        'kind': 'measure',
                        'marks': [
                            {
                                'kind': 'marquee',
                                'rect': {'x': 10, 'y': 20, 'w': 120, 'h': 48},
                                'label': '120 × 48 px',
                            }
                        ],
                        'disposition': 'instruction',
                        'units': 'css-px',
                        'dpr': 2,
                        'zoom': 1,
                        'scroll': {'x': 0, 'y': 0},
                        'caps': {},
                    },
                )
            ]
        )

    def test_it_parses_as_a_measurement_and_keeps_the_mark(self):
        packet = parse_packet(self._stored_marquee_packet())
        assert packet.warnings == []
        (entry,) = packet.active_entries()
        assert entry.intent['marks'][0]['kind'] == 'marquee'

    def test_the_fixture_really_is_selectorless(self):
        # The guard on the guard. This shape is worth pinning only while it stays the shape
        # the retired client actually wrote; a default creeping back in is silent otherwise.
        packet = parse_packet(self._stored_marquee_packet())
        (entry,) = packet.active_entries()
        assert packet.entry_targets(entry) == []

    def test_the_brief_says_no_element_was_named(self):
        # The consequence that matters, and the requirement's central promise: a consumer
        # cannot be misled into thinking an element was resolved. With `t_7` in place the
        # brief carried `css selector (this build): main > section...` and an ELEMENTS block.
        _, _, model = run([('refuse', {'reason': 'x'})], body=self._stored_marquee_packet())
        brief = model.transcripts[0][0].text
        assert 'css selector (this build)' not in brief

    def test_the_loop_runs_and_the_mark_gets_a_verdict(self):
        got, _, _ = run(
            [('answer', {'path': TSX, 'line': 2, 'kind': 'definition', 'confidence': 'B'})],
            body=self._stored_marquee_packet(),
        )
        assert got.verdict.chosen.path == TSX
        assert got.verdict.refused is False

    def test_the_marks_own_numbers_reach_the_model_verbatim(self):
        # The pin that a whitelist would break: the rect and its label are the ONLY evidence
        # this mark has, so a read path that quietly drops the shape loses the mark entirely
        # while still producing a verdict that looks fine.
        _, _, model = run([('refuse', {'reason': 'x'})], body=self._stored_marquee_packet())
        brief = model.transcripts[0][0].text
        assert 'marquee' in brief
        assert '"w": 120' in brief and '"h": 48' in brief
        # `\u00d7`, not `×`: the blob is `json.dumps(..., ensure_ascii=True)` (the default),
        # so every non-ASCII glyph in a label arrives escaped. Valid JSON, and a model reads
        # it — asserted as it really is rather than as it reads on screen, because a test
        # that pretends otherwise is the kind that gets "fixed" by loosening it.
        assert '120 \\u00d7 48 px' in brief

    def test_a_whole_packet_of_them_resolves_mark_for_mark(self):
        body = self._stored_marquee_packet()
        body['entries'] = [dict(body['entries'][0], entry_id=f'e_{n}') for n in (1, 2, 3)]
        sink = ListSink()
        resolve_packet(
            parse_packet(body),
            repo=FakeRepo(FILES),
            model=ScriptedModel([('refuse', {'reason': 'x'})] * 3),
            sink=sink,
        )
        assert len(sink.verdicts) == 3


if __name__ == '__main__':
    unittest.main()
