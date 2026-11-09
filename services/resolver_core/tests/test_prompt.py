"""What the model is actually told about a mark — and what it is told it was NOT told.

The verbatim intent blob is the ONLY path a draw mark's numbers take to the model:
`extension_marks.change_lines` reads nothing under `intent.marks`, so a box's `rect` and
label reach the brief here or nowhere.

Run: PYTHONPATH=services python -m unittest resolver_core.tests.test_prompt
"""

import json
import unittest

from resolver_core import fixture_packets as fx
from resolver_core import resolve_prompt as rp
from resolver_core.packet import parse_packet


def brief_for(intent) -> str:
    """The brief for one entry carrying `intent`, built through the real parser."""
    body = fx.packet([fx.entry('e_1', mode='draw', intent=intent)], [fx.target()])
    packet = parse_packet(body)
    entry = packet.entries[0]
    return rp.build_brief(packet, entry, packet.entry_targets(entry), [])


def draw_intent(pen_points: int, *, extra_marks: int = 0) -> dict:
    """A draw entry as `areaEntry.addDrawEntry` writes it: a pen stroke, then a labelled box.

    The ORDER is the bug. `sort_keys=True` puts `marks` last, and the pen's `points` array is
    unbounded (`makePen` commits above 3 points; pointermove fires at 60-120Hz), so the box
    that carries the only measurement is what gets pushed past a whole-blob slice.
    """
    marks = [{'kind': 'pen', 'points': [{'x': i, 'y': i * 2} for i in range(pen_points)]}]
    marks += [{'kind': 'note', 'label': f'note {i}', 'text': 'x' * 120} for i in range(extra_marks)]
    marks.append(
        {'kind': 'rect', 'rect': {'x': 10, 'y': 20, 'w': 120, 'h': 48}, 'label': '120 x 48px'}
    )
    return {
        'kind': 'area',
        'dpr': 2,
        'units': 'css-px',
        'bounds': {'x': 0, 'y': 0, 'w': 400, 'h': 300},
        'marks': marks,
    }


class ALabelledMarkSurvivesALoudNeighbour(unittest.TestCase):
    """THE BUG: `json.dumps(...)[:2000]` sliced the whole blob, so a long pen stroke drawn
    BEFORE a box silently dropped that box's rect and label. The brief ended mid-array with no
    marker, no caveat on the packet, and a normal-looking verdict."""

    def test_a_small_entry_is_unchanged(self):
        got = brief_for(draw_intent(3))
        self.assertIn('"rect"', got)
        self.assertIn('120 x 48px', got)
        self.assertNotIn('NOTE:', got)

    def test_the_box_survives_a_pen_stroke_that_used_to_bury_it(self):
        # 27+ points was the measured threshold at which the box fell off entirely.
        got = brief_for(draw_intent(400))
        self.assertIn('120 x 48px', got)
        self.assertIn('"rect"', got)

    def test_the_thinned_stroke_says_how_much_it_dropped(self):
        got = brief_for(draw_intent(400))
        self.assertIn('points_omitted', got)
        self.assertIn('stroke(s) above have had their points list shortened', got)

    def test_a_stroke_short_enough_to_keep_is_not_thinned(self):
        got = brief_for(draw_intent(rp.POINTS_KEPT))
        self.assertNotIn('points_omitted', got)


class NothingIsDroppedInSilence(unittest.TestCase):
    """The repo's own rule, from `types/target.ts`: "Every cap is surfaced — a silent
    truncation is under-estimated rather than unknown"."""

    def test_dropped_marks_are_counted_out_loud(self):
        got = brief_for(draw_intent(3, extra_marks=60))
        self.assertIn('are NOT shown above', got)
        self.assertIn('INCOMPLETE evidence', got)

    def test_the_blob_still_respects_the_budget(self):
        got = brief_for(draw_intent(400, extra_marks=60))
        start = got.index('INTENT (verbatim')
        blob = got[start:].split('\n', 1)[1]
        self.assertLessEqual(len(blob.split('\nNOTE:')[0]), rp.INTENT_BUDGET + 1)

    def test_what_survives_is_still_parseable_json(self):
        # Dropping whole marks from the end beats slicing mid-JSON: a model that cannot parse
        # what it was given learns nothing from it.
        blob, _ = rp._intent_blob(draw_intent(3, extra_marks=60))
        json.loads(blob)

    def test_a_non_dict_intent_does_not_raise(self):
        # `intent` is OPEN PAYLOAD — nothing validates it.
        for hostile in ('just a string', 7, ['a', 'b'], None):
            with self.subTest(intent=hostile):
                blob, notes = rp._intent_blob(hostile)
                self.assertIsInstance(blob, str)
                self.assertEqual(notes, [])


if __name__ == '__main__':
    unittest.main()
