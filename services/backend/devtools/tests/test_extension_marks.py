"""How a mark is DESCRIBED to the coding agent.

Split out of test_extension_arc.py when that file crossed the 500-line ceiling. It sits
on its own because the thing it pins is narrow and was expensive to get wrong: a ticket
that names a location but not a change is not an instruction, and the agent rightly
refuses it.
"""

from django.test import TestCase


class MarkDescriptionTests(TestCase):
    """The ticket has to say WHAT to change, not only where.

    Found end to end on a real repo: a text edit reached the coding agent as
    "element mark e_1" with no before/after anywhere in the ticket or the PR body. The agent
    refused rather than inventing the new copy — the right call — and the ticket blocked. A
    location without a change is not an instruction.
    """

    def _entry(self, intent, mode='pick'):
        from devtools.extension import marks as extension_marks

        class E:
            pass

        e = E()
        e.intent = intent
        e.mode = mode
        e.note = ''
        e.entry_id = 'e_1'
        return extension_marks, e

    def test_a_text_edit_carries_its_before_and_after(self):
        marks, e = self._entry({'kind': 'text', 'from': 'Start Interview', 'to': 'Begin Interview'})
        line = marks.describe(e)
        self.assertIn('Start Interview', line)
        self.assertIn('Begin Interview', line)
        self.assertNotIn('element mark', line)

    def test_a_style_step_carries_the_property_and_both_values(self):
        marks, e = self._entry(
            {'kind': 'style', 'property': 'padding', 'side': 'all', 'from': '16px', 'to': '24px'}
        )
        line = marks.describe(e)
        self.assertIn('padding', line)
        self.assertIn('16px', line)
        self.assertIn('24px', line)

    def test_a_measurement_carries_its_should_be(self):
        marks, e = self._entry(
            {'kind': 'measure', 'should_be': {'property': 'gap', 'from': '16px', 'to': '24px'}},
            mode='measure',
        )
        line = marks.describe(e)
        self.assertIn('gap', line)
        self.assertIn('24px', line)

    def test_a_reverted_capture_still_describes_nothing_to_do(self):
        # The tombstone: the designer put the value BACK, so there is no change to make.
        marks, e = self._entry({'kind': 'style_diff', 'reverted': True}, mode='devtools_capture')
        self.assertEqual(marks.change_lines(e), [])


class DevtoolsDeclarationTests(TestCase):
    """A DevTools capture's declarations use from/to, not before/after.

    Reading only value/after/before printed "margin-bottom: None" into the ticket and the PR
    body — a change with no values in it, which is not an instruction the coding agent can
    act on. Seen on a real capture from a real page.
    """

    def _entry(self, declarations):
        from devtools.extension import marks as extension_marks

        class E:
            pass

        e = E()
        e.intent = {'kind': 'style_diff', 'selector': '.card', 'declarations': declarations}
        e.mode = 'devtools_capture'
        e.note = ''
        e.entry_id = 'e_1'
        return extension_marks, e

    def test_a_changed_declaration_carries_both_values(self):
        marks, e = self._entry([{'property': 'padding-bottom', 'from': '28px', 'to': '33px'}])
        line = marks.change_lines(e)[0]
        self.assertIn('28px', line)
        self.assertIn('33px', line)
        self.assertNotIn('None', line)

    def test_an_added_declaration_has_no_before_and_says_so(self):
        # kind:'added' arrives with from:'' — the property did not exist before.
        marks, e = self._entry(
            [{'property': 'margin-bottom', 'from': '', 'to': '50px', 'kind': 'added'}]
        )
        line = marks.change_lines(e)[0]
        self.assertIn('50px', line)
        self.assertNotIn('None', line)

    def test_a_declaration_with_no_new_value_is_not_an_instruction(self):
        """The comment above this code has claimed since it was written that
        "margin-bottom: None" was fixed. It was not, for the case where NO new value is
        present at all: `{'property': 'padding'}` rendered `padding: None` and
        `{'property': 'margin-bottom', 'from': '16px'}` rendered
        `margin-bottom: 16px → None`. That string is what `_what_to_do` hands the coding
        agent as the instruction, and `None` is not a CSS value — the agent either refuses
        (and the ticket blocks) or guesses. The pick/measure branch below already guards
        with `after not in (None, '')`; this is the same guard on the branch above it.
        """
        marks, e = self._entry(
            [{'property': 'padding'}, {'property': 'margin-bottom', 'from': '16px'}]
        )
        self.assertEqual(marks.change_lines(e), [])

    def test_a_removed_declaration_survives_beside_a_changed_one(self):
        """THE REGRESSION THE NO-NEW-VALUE GUARD INTRODUCED.

        A deletion is not "no value supplied" — the client says so explicitly:
        `declarationDiff.ts:46` emits `{kind: 'removed', from, to: ''}` and its own
        interface comment reads "Empty string on `removed`". The guard skips `''`, so the
        deletion vanished from the instruction while the mark stayed stamped APPLIED — a
        designer deletes `gap` and edits `padding` in one rule, and only the padding is
        ever mentioned.

        It hid because the `summary` fallback fires only `if not lines`: with a surviving
        `changed` declaration the list is non-empty, so the recovery never runs. A
        removal-ONLY entry therefore looks fine, which is exactly what the two tests added
        beside this one exercise.
        """
        marks, e = self._entry(
            [
                {'property': 'gap', 'kind': 'removed', 'from': '8px', 'to': ''},
                {'property': 'padding', 'kind': 'changed', 'from': '16px', 'to': '24px'},
            ]
        )
        lines = marks.change_lines(e)
        self.assertEqual(len(lines), 2, lines)
        self.assertIn('padding: 16px → 24px', lines)
        # The deletion must read as an instruction to remove, never as a value.
        gap = next(line for line in lines if line.startswith('gap'))
        self.assertIn('8px', gap)
        self.assertNotIn('None', gap)
        self.assertNotRegex(gap, r'→\s*$')

    def test_a_removal_only_entry_still_says_what_was_removed(self):
        marks, e = self._entry([{'property': 'gap', 'kind': 'removed', 'from': '8px', 'to': ''}])
        lines = marks.change_lines(e)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn('8px', lines[0])
        self.assertNotIn('None', lines[0])

    def test_a_declaration_whose_value_is_null_falls_back_to_from_and_to(self):
        """`.get('value', .get('after', .get('to')))` returns the PRESENT-but-null `value`
        rather than falling through to `to` — a default only fires on a missing key. A
        client that sends `value: null` beside a real `to` was printing `None` over the
        answer it had."""
        marks, e = self._entry([{'property': 'padding', 'value': None, 'to': '24px'}])
        self.assertEqual(marks.change_lines(e), ['padding: 24px'])


class NamelessMarkTests(TestCase):
    """The last consumer of a mark's name that was not moved onto `entry_ref`.

    `describe()` falls back to `entry.entry_id`, which `resolver_core.packet.as_str` makes
    `''` for exactly the marks the canonical-ref work was about — the ones whose client sent
    no usable id. So the ticket title, the commit subject and the PR bullet all read
    `'element mark '`: a dangling name, and no identity at all in a body that may hold two of
    them. This module is a LEAF and cannot compute the ref (that needs the entry's POSITION,
    and the import goes the other way), so it names what the mark itself carries.
    """

    def _entry(self, entry_id='', page_path='/pricing'):
        from devtools.extension import marks as extension_marks

        class E:
            pass

        e = E()
        e.intent = {}
        e.mode = 'element'
        e.note = ''
        e.entry_id = entry_id
        e.page_path = page_path
        return extension_marks, e

    def test_a_nameless_mark_is_not_described_by_a_dangling_name(self):
        marks, e = self._entry()
        self.assertEqual(marks.describe(e), 'element mark on /pricing')

    def test_a_named_mark_still_carries_its_name(self):
        marks, e = self._entry(entry_id='e_1')
        self.assertEqual(marks.describe(e), 'element mark e_1')

    def test_a_nameless_mark_with_no_page_still_says_what_it_is(self):
        marks, e = self._entry(page_path='')
        self.assertEqual(marks.describe(e), 'element mark')
