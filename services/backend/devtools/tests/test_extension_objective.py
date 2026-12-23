"""The evidence objective (EVIDENCE_THROUGH_PLAN §5) — rendering, not resolution.

PURE tests: `extension_objective.compose` reads a parsed packet and returns text, no DB
and no model, so this module runs without Postgres. What it pins is the CONTRACT half of
the objective — the trailer key per mark, the standing rules block, the could_not_place
line — because the runner and the ledger parse those shapes; and the DEGRADATION half —
old packets without the phase-1 `duplicates`/`elements` intent fields render cleanly,
and a mark whose open payload defeats the renderer still ships with its key.

Run:
    cd services/backend && python -m unittest devtools.tests.test_extension_objective -v
"""

import os
import unittest

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from resolver_core import parse_packet

from devtools.extension import objective as extension_objective
from devtools.tests.test_extension_arc import entry, packet, target


def compose(body, **kw):
    return extension_objective.compose(parse_packet(body), **kw)


class MarksInOrderTests(unittest.TestCase):
    def test_marks_render_in_packet_order_with_their_refs(self):
        body = packet(
            [entry('e_1', ['t_1']), entry('e_2', ['t_2']), entry('e_3', ['t_3'])],
            ['t_1', 't_2', 't_3'],
        )
        text = compose(body)
        one = text.index('MARK 1 of 3')
        two = text.index('MARK 2 of 3')
        three = text.index('MARK 3 of 3')
        self.assertLess(one, two)
        self.assertLess(two, three)
        for ref in ('e_1', 'e_2', 'e_3'):
            self.assertIn(f'Varic-Mark: {ref}', text)

    def test_a_nameless_mark_gets_its_positional_ref(self):
        body = packet([entry('e_1', ['t_1'])], ['t_1'])
        del body['entries'][0]['entry_id']
        text = compose(body)
        self.assertIn('Varic-Mark: e#0', text)

    def test_a_superseded_mark_is_not_rendered(self):
        first = entry('e_1', ['t_1'])
        again = entry('e_2', ['t_1'])
        again['supersedes'] = 'e_1'
        text = compose(packet([first, again], ['t_1']))
        self.assertIn('MARK 1 of 1', text)
        self.assertNotIn('Varic-Mark: e_1\n', text + '\n')
        self.assertIn('Varic-Mark: e_2', text)


class StandingRulesTests(unittest.TestCase):
    def _text(self):
        return compose(packet([entry('e_1', ['t_1'])], ['t_1']))

    def test_the_rules_block_is_present_and_machine_shapes_are_exact(self):
        text = self._text()
        self.assertIn('ONE COMMIT PER MARK', text)
        self.assertIn('Varic-Mark:', text)
        self.assertIn('VARIC-MARK-RESULT: <mark key> could_not_place — <short reason>', text)
        self.assertIn('NAME the runner-up', text)
        self.assertIn('When a mark says what it applies to, follow it', text)
        self.assertIn('Never widen beyond the marks', text)

    def test_region_draw_marks_carry_the_primary_element_rule(self):
        text = self._text()
        self.assertIn(
            'For region/draw marks: the note is about the PRIMARY element the box wraps', text
        )
        self.assertIn('containers listed as context are not the target', text)
        self.assertIn('READ it before choosing what to change', text)

    def test_no_resolver_verdict_vocabulary(self):
        """§9's structural assertion: no objective text contains a WHERE verdict."""
        text = self._text()
        self.assertNotIn('WHERE:', text)
        self.assertNotIn('Change ONLY this', text)
        self.assertNotIn('evidence class', text.lower())


class EvidenceBlockTests(unittest.TestCase):
    def test_the_block_carries_note_measure_selectors_and_text(self):
        body = packet([entry('e_1', ['t_1'], note='make it pop')], ['t_1'])
        text = compose(body)
        self.assertIn('The designer wrote: "make it pop"', text)
        self.assertIn('padding: 16px → 24px', text)
        self.assertIn('selector: div.t_1', text)
        self.assertIn('own text: "Upgrade t_1"', text)

    def test_the_page_is_named_per_mark(self):
        body = packet([entry('e_1', ['t_1'])], ['t_1'])
        body['entries'][0]['page'] = {'url': 'https://app.customer.com/demo', 'path': '/demo'}
        text = compose(body)
        self.assertIn('on https://app.customer.com/demo', text)

    def test_ancestry_renders_as_one_line(self):
        body = packet([entry('e_1', ['t_1'])], ['t_1'])
        body['targets']['t_1']['ancestors'] = [
            {'tag': 'section', 'id': 'cards'},
            {'tag': 'main'},
            {'tag': 'body'},
        ]
        text = compose(body)
        self.assertIn('ancestry: section#cards < main < body', text)

    def test_a_source_hint_renders_only_when_the_packet_carries_one(self):
        body = packet([entry('e_1', ['t_1'])], ['t_1'])
        self.assertNotIn('Source hint', compose(body))
        body['targets']['t_1']['identity']['framework'] = {
            'file': 'src/app/page.tsx',
            'line': 12,
            'source': 'sourcemap',
        }
        text = compose(body)
        self.assertIn('Source hint: src/app/page.tsx:12 (via sourcemap)', text)

    def test_devtools_capture_renders_its_authored_rule(self):
        mark = entry(
            'e_1',
            ['t_1'],
            mode='devtools_diff',
            intent={
                'kind': 'style_diff',
                'selector': '.cards .card',
                'declarations': [{'property': 'margin-bottom', 'before': '20px', 'value': '60px'}],
            },
        )
        text = compose(packet([mark], ['t_1']))
        self.assertIn('margin-bottom: 20px → 60px', text)
        self.assertIn('authored rule `.cards .card`', text)


class IntentExtrasTests(unittest.TestCase):
    """The phase-1 capture upgrades ride the OPEN intent payload: render when present,
    silent when absent — an old packet must not look degraded."""

    def _with_intent(self, extra):
        intent = {'kind': 'ink', **extra}
        body = packet([entry('e_1', ['t_1', 't_2'], mode='region', intent=intent)], ['t_1', 't_2'])
        return compose(body)

    def test_duplicates_render_when_present(self):
        text = self._with_intent(
            {
                'duplicates': [
                    {'selector': 'nav > span', 'text': 'Samvaad', 'where': 'inside <nav>, top bar'},
                    {'selector': 'header h1', 'text': 'Samvaad'},
                ]
            }
        )
        self.assertIn('2 similar element(s)', text)
        self.assertIn('nav > span', text)
        self.assertIn('inside <nav>, top bar', text)

    def test_elements_render_when_present(self):
        text = self._with_intent(
            {'elements': [{'tag': 'div', 'text': 'Advocacy that listens'}, {'tag': 'div'}]}
        )
        self.assertIn('Elements under the mark (2 captured):', text)
        self.assertIn('Advocacy that listens', text)

    def test_an_old_packet_without_them_renders_cleanly(self):
        text = self._with_intent({})
        self.assertNotIn('similar element', text)
        self.assertNotIn('Elements under the mark', text)

    def test_hostile_shapes_never_raise(self):
        text = self._with_intent({'duplicates': [7, None, {'x': object()}], 'elements': 'nope'})
        self.assertIn('Varic-Mark: e_1', text)


class SalienceTests(unittest.TestCase):
    """The live-run bug: a box tightly around a button intersected the button,
    a caption and `main`, and the flat list let the agent repaint the page container. A
    region/draw mark whose intent carries `elements_ranked` (lockstep with its targets)
    now renders WHICH element the box wraps and which merely contains it."""

    ROWS = [
        {'label': 'a.block', 'box_coverage': 0.87, 'self_coverage': 0.95},
        {'label': 'p.text-gray-500', 'box_coverage': 0.15, 'self_coverage': 1.0},
        {'label': 'main.min-h-screen', 'box_coverage': 1.0, 'self_coverage': 0.02},
    ]

    def _compose(self, rows, mode='region', tids=('t_1', 't_2', 't_3')):
        intent = {'kind': 'region', 'elements_ranked': rows}
        body = packet([entry('e_1', list(tids), mode=mode, intent=intent)], list(tids))
        return compose(body)

    def test_the_wrapped_element_is_labeled_primary_with_its_box_share(self):
        text = self._compose(self.ROWS)
        self.assertIn(
            'Target evidence (button) — primary — the box wraps this element (87% of the box):',
            text,
        )

    def test_a_container_is_labeled_context_not_target(self):
        text = self._compose(self.ROWS)
        self.assertIn(
            'Target evidence (button) — container (holds the whole box — context, not the target):',
            text,
        )

    def test_a_partial_overlap_is_merely_also_under_the_box(self):
        text = self._compose(self.ROWS)
        self.assertIn('Target evidence (button) — also under the box:', text)

    def test_only_the_top_ranked_wrapped_element_is_primary(self):
        rows = [
            {'label': 'a.block', 'box_coverage': 0.87, 'self_coverage': 0.95},
            {'label': 'span.inner', 'box_coverage': 0.6, 'self_coverage': 1.0},
        ]
        text = self._compose(rows, tids=('t_1', 't_2'))
        self.assertEqual(text.count('primary — the box wraps this element'), 1)
        self.assertIn('(87% of the box)', text)

    def test_draw_marks_render_salience_too(self):
        text = self._compose(self.ROWS, mode='draw')
        self.assertIn('primary — the box wraps this element (87% of the box)', text)

    def test_an_old_packet_without_the_ranking_renders_flat(self):
        text = self._compose(None)
        self.assertIn('Target evidence (button):', text)
        self.assertNotIn('primary —', text)
        self.assertNotIn('container (holds the whole box', text)

    def test_a_ranking_out_of_lockstep_with_the_targets_renders_flat(self):
        text = self._compose(self.ROWS[:2])
        self.assertIn('Target evidence (button):', text)
        self.assertNotIn('primary —', text)

    def test_a_non_area_mode_never_renders_salience(self):
        intent = {'kind': 'style_diff', 'elements_ranked': [self.ROWS[0]]}
        body = packet([entry('e_1', ['t_1'], mode='pick', intent=intent)], ['t_1'])
        text = compose(body)
        self.assertNotIn('primary —', text)

    def test_hostile_row_shapes_render_flat_and_never_raise(self):
        for rows in (
            'nope',
            [7, None],
            [{'label': 'a', 'box_coverage': 'high', 'self_coverage': 1.0}],
            [{'label': 'a', 'box_coverage': True, 'self_coverage': 1.0}],
            [{'label': 'a'}],
        ):
            text = self._compose(
                rows,
                tids=('t_1',)
                if isinstance(rows, list) and len(rows) == 1
                else ('t_1', 't_2', 't_3'),
            )
            self.assertIn('Varic-Mark: e_1', text)
            self.assertNotIn('primary —', text)


class BlindSpotTests(unittest.TestCase):
    def test_blind_spots_travel_with_the_mark(self):
        body = packet([entry('e_1', ['t_1'])], ['t_1'])
        body['targets']['t_1']['matched_rules'] = [
            {'sheet': 'https://cdn.example/app.css', 'readable': False, 'reason': 'cross-origin'}
        ]
        text = compose(body)
        self.assertIn('could NOT see', text)
        self.assertIn('cross-origin', text)


class HeaderTests(unittest.TestCase):
    def test_one_page_is_named_and_two_pages_are_counted(self):
        body = packet([entry('e_1', ['t_1'])], ['t_1'])
        text = compose(body, default_page='https://app.customer.com/pricing')
        self.assertIn('marked directly on https://app.customer.com/pricing', text)

        marks = [entry('e_1', ['t_1']), entry('e_2', ['t_2'])]
        marks[0]['page'] = {'path': '/pricing'}
        marks[1]['page'] = {'path': '/demo'}
        text = compose(packet(marks, ['t_1', 't_2']))
        self.assertIn('2 pages of one site', text)

    def test_target_fixture_is_the_shape_this_suite_assumes(self):
        """`target()` is shared with the DB suites; a drifted fixture would quietly turn
        every rendering assertion above into a test of the fallback paths."""
        parsed = parse_packet(packet([entry('e_1', ['t_1'])], ['t_1']))
        t = parsed.entry_targets(parsed.entries[0])[0]
        self.assertEqual(t.css_stable, 'div.t_1')
        self.assertEqual(t.text_own, 'Upgrade t_1')
        self.assertIs(type(target('t_9')), dict)


if __name__ == '__main__':
    unittest.main()


class MeasurementFactsTests(unittest.TestCase):
    """The numbers the measure tools and draw ink computed reach the objective. Round 5
    asked how measure works at all: the old resolver saw the intent blob, the agent never
    did, so an arrow across a 432px gap arrived with the 432 missing."""

    def _entry(self, mode, marks, note=''):
        from resolver_core import parse_packet

        packet = {
            'schema': 'varic.extension.packet/1',
            'page': {'url': 'https://x.test/'},
            'entries': [
                {
                    'entry_id': 'e1',
                    'mode': mode,
                    'note': note,
                    'targets': [],
                    'intent': {'kind': mode, 'marks': marks},
                }
            ],
            'targets': {},
        }
        return parse_packet(packet).entries[0]

    def test_a_gap_measurement_reaches_the_objective(self):
        from devtools.extension import marks as extension_marks

        entry = self._entry(
            'measure',
            [
                {
                    'kind': 'gap',
                    'axis': 'y',
                    'distance': 28,
                    'other': 4,
                    'rect': {'x': 0, 'y': 0, 'w': 10, 'h': 28},
                    'from': 'h2.title',
                    'to': 'p.sub',
                    'label': '28px',
                },
            ],
        )
        lines = extension_marks.measurement_lines(entry)
        self.assertEqual(lines, ['measured gap: 28px vertical between h2.title and p.sub'])

    def test_an_arrow_span_reaches_the_objective(self):
        from devtools.extension import marks as extension_marks

        entry = self._entry(
            'draw',
            [
                {
                    'kind': 'arrow',
                    'from': {'x': 0, 'y': 0},
                    'to': {'x': 432, 'y': 6},
                    'axis': 'x',
                    'span': 432,
                    'label': '432px',
                },
            ],
        )
        self.assertEqual(
            extension_marks.measurement_lines(entry),
            ['arrow drawn across 432px horizontal'],
        )

    def test_size_inset_rect_and_pen_render_defensively(self):
        from devtools.extension import marks as extension_marks

        entry = self._entry(
            'measure',
            [
                {'kind': 'size', 'rect': {}, 'selector': 'div.card', 'label': '480 × 320 px'},
                {
                    'kind': 'inset',
                    'insets': {},
                    'outer': 'section',
                    'inner': 'div.card',
                    'label': '24 / 24 / 32 / 24 px',
                },
                {'kind': 'rect', 'rect': {}, 'label': '200 × 100px'},
                {'kind': 'pen', 'points': [{'x': 1, 'y': 1}]},
                'garbage-not-a-dict',
            ],
        )
        lines = extension_marks.measurement_lines(entry)
        self.assertEqual(
            lines,
            [
                'measured size: 480 × 320 px of div.card',
                'measured insets: 24 / 24 / 32 / 24 px (div.card inside section)',
                'box drawn over an area of 200 × 100px',
                'freehand stroke (see the screenshot)',
            ],
        )

    def test_facts_render_in_the_objective_block(self):
        text = compose(
            {
                'schema': 'varic.extension.packet/1',
                'page': {'url': 'https://x.test/'},
                'entries': [
                    {
                        'entry_id': 'e1',
                        'mode': 'measure',
                        'note': 'tighten this gap',
                        'targets': [],
                        'intent': {
                            'kind': 'measure',
                            'marks': [
                                {
                                    'kind': 'gap',
                                    'axis': 'x',
                                    'distance': 12,
                                    'other': 0,
                                    'rect': {},
                                    'from': 'a',
                                    'to': 'b',
                                    'label': '12px',
                                }
                            ],
                        },
                    }
                ],
                'targets': {},
            }
        )
        self.assertIn('What the designer measured on the page (css-px):', text)
        self.assertIn('measured gap: 12px horizontal between a and b', text)
