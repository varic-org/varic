"""knowledge_core — pure unit tests for the storage-free product-intent KB core.

No Django, no DB, no fixtures: run with `python -m unittest knowledge_core.tests.test_knowledge_core`
from `services/` (or with PYTHONPATH=services). Guards VERTICALS_TO_KNOWLEDGE_PLAN §2.4 — the
caps, the render shape, and the visible truncation marker — in the ONE place both stacks read
them from, so a cloud/local divergence has nowhere to hide.
"""

import unittest

import knowledge_core as core


def _row(id, text, *, status=core.STATUS_BLESSED, position=0) -> dict:
    return {'id': id, 'text': text, 'status': status, 'position': position}


class RenderTest(unittest.TestCase):
    def test_empty_kb_renders_nothing_not_an_empty_header(self):
        self.assertEqual(core.render_knowledge([]), '')

    def test_all_retired_renders_nothing(self):
        rows = [_row(1, 'gone', status=core.STATUS_RETIRED)]
        self.assertEqual(core.render_knowledge(rows), '')

    def test_header_then_one_dash_line_per_entry(self):
        rows = [
            _row(1, 'We sell to solo developers.', position=0),
            _row(2, 'Never charge before the first PR.', position=1),
        ]
        self.assertEqual(
            core.render_knowledge(rows),
            (
                '## Product intent (maintainer-blessed)\n'
                '- We sell to solo developers.\n'
                '- Never charge before the first PR.'
            ),
        )

    def test_position_asc_not_insertion_order(self):
        rows = [_row(1, 'second', position=5), _row(2, 'first', position=1)]
        self.assertEqual(core.render_knowledge(rows).splitlines()[1:], ['- first', '- second'])

    def test_equal_positions_break_on_pk_deterministically(self):
        rows = [_row(9, 'nine', position=0), _row(2, 'two', position=0)]
        self.assertEqual(core.render_knowledge(rows).splitlines()[1:], ['- two', '- nine'])

    def test_proposed_and_retired_are_never_injected(self):
        rows = [
            _row(1, 'blessed one'),
            _row(2, 'draft', status=core.STATUS_PROPOSED),
            _row(3, 'old', status=core.STATUS_RETIRED),
        ]
        self.assertEqual(core.render_knowledge(rows).splitlines()[1:], ['- blessed one'])

    def test_blank_text_is_not_a_bullet(self):
        rows = [_row(1, '   '), _row(2, 'real')]
        self.assertEqual(core.render_knowledge(rows).splitlines()[1:], ['- real'])


class TruncationTest(unittest.TestCase):
    def _fat_rows(self, n):
        # 300-char entries — the model's own max_length, so this is the real worst case.
        return [_row(i, 'x' * core.TEXT_MAX_CHARS, position=i) for i in range(n)]

    def test_under_budget_carries_no_marker(self):
        out = core.render_knowledge(self._fat_rows(5))
        self.assertNotIn('knowledge truncated', out)
        self.assertEqual(len(out.splitlines()), 6)

    def test_over_budget_truncates_at_an_entry_boundary(self):
        out = core.render_knowledge(self._fat_rows(core.KB_MAX_ENTRIES))
        body, marker = out.rsplit('\n', 1)
        # Every kept line is a WHOLE entry — no half-sentence anywhere.
        for line in body.splitlines()[1:]:
            self.assertEqual(line, '- ' + 'x' * core.TEXT_MAX_CHARS)
        self.assertLessEqual(len(body), core.KB_MAX_INJECT_CHARS)
        self.assertTrue(marker.startswith('[knowledge truncated: '))

    def test_the_marker_names_the_dropped_count(self):
        rows = self._fat_rows(core.KB_MAX_ENTRIES)
        out = core.render_knowledge(rows)
        kept = len(out.splitlines()) - 2  # header + marker
        self.assertEqual(
            out.splitlines()[-1], core.TRUNCATION_MARKER.format(n=core.KB_MAX_ENTRIES - kept)
        )

    def test_truncation_never_cherry_picks_a_later_short_entry(self):
        # A tiny entry AFTER the one that overflowed must stay dropped: the block is the
        # author's top-N in their own order, not "whatever fit".
        rows = self._fat_rows(20) + [_row(99, 'tiny', position=99)]
        out = core.render_knowledge(rows)
        self.assertNotIn('- tiny', out)

    def test_injected_ids_match_the_rendered_lines(self):
        rows = self._fat_rows(core.KB_MAX_ENTRIES)
        out = core.render_knowledge(rows)
        kept = len(out.splitlines()) - 2
        self.assertEqual(core.injected_ids(rows), [r['id'] for r in rows[:kept]])

    def test_injected_ids_empty_when_nothing_is_blessed(self):
        self.assertEqual(core.injected_ids([_row(1, 'x', status=core.STATUS_RETIRED)]), [])


class CapTest(unittest.TestCase):
    def test_cap_is_thirty(self):
        self.assertEqual(core.KB_MAX_ENTRIES, 30)
        self.assertEqual(core.KB_MAX_INJECT_CHARS, 4800)

    def test_cap_reached_only_at_the_limit(self):
        self.assertFalse(core.cap_reached(core.KB_MAX_ENTRIES - 1))
        self.assertTrue(core.cap_reached(core.KB_MAX_ENTRIES))
        self.assertTrue(core.cap_reached(core.KB_MAX_ENTRIES + 1))

    def test_retired_entries_free_their_slot(self):
        self.assertFalse(core.counts_toward_cap({'status': core.STATUS_RETIRED}))
        self.assertTrue(core.counts_toward_cap({'status': core.STATUS_BLESSED}))
        self.assertTrue(core.counts_toward_cap({'status': core.STATUS_PROPOSED}))
        self.assertTrue(core.counts_toward_cap({}))  # missing status ⇒ blessed

    def test_cap_message_names_the_number_and_the_way_out(self):
        self.assertIn('30', core.CAP_MESSAGE)
        self.assertIn('Retire', core.CAP_MESSAGE)

    def test_the_four_400s_are_verbatim_the_cloud_adapters(self):
        # These strings are asserted as LITERALS because that is the contract: the cloud
        # adapter (devtools/api/__init__.py) still spells them out inline, so the only thing keeping
        # anyone from getting two different explanations of the same rule on web and on
        # desktop is that these match. If one side changes wording, this goes red.
        self.assertEqual(
            core.CAP_MESSAGE,
            'Knowledge base is full (30 entries max). Retire an entry before adding another.',
        )
        self.assertEqual(
            core.CAP_MESSAGE_RESTORE,
            'Knowledge base is full (30 entries max). Retire an entry before restoring another.',
        )
        self.assertEqual(core.BLANK_TEXT_MESSAGE, 'Entry text is required.')
        self.assertEqual(
            core.LONG_TEXT_MESSAGE, 'Entry must be 300 characters or fewer — one intent per entry.'
        )


class InjectedStampTest(unittest.TestCase):
    """The provenance a claim records: what was INJECTED, never what was available."""

    def test_stamp_carries_ids_texts_and_an_empty_lesson_list(self):
        rows = [_row(1, 'first', position=0), _row(2, 'second', position=1)]
        block, stamp = core.injected_stamp(rows)
        self.assertEqual(block, core.render_knowledge(rows))
        self.assertEqual(
            stamp, {'kb_ids': [1, 2], 'kb_texts': ['first', 'second'], 'lesson_ids': []}
        )

    def test_retired_and_proposed_entries_are_not_in_the_stamp(self):
        rows = [
            _row(1, 'blessed'),
            _row(2, 'draft', status=core.STATUS_PROPOSED),
            _row(3, 'old', status=core.STATUS_RETIRED),
        ]
        _block, stamp = core.injected_stamp(rows)
        self.assertEqual(stamp['kb_ids'], [1])
        self.assertEqual(stamp['kb_texts'], ['blessed'])

    def test_a_truncated_away_entry_is_absent_from_the_stamp(self):
        rows = [_row(i, 'x' * core.TEXT_MAX_CHARS, position=i) for i in range(core.KB_MAX_ENTRIES)]
        block, stamp = core.injected_stamp(rows)
        kept = len(block.splitlines()) - 2  # header + truncation marker
        self.assertEqual(len(stamp['kb_ids']), kept)
        self.assertLess(kept, core.KB_MAX_ENTRIES)

    def test_empty_kb_stamps_empty_lists_not_a_missing_key(self):
        self.assertEqual(
            core.injected_stamp([])[1], {'kb_ids': [], 'kb_texts': [], 'lesson_ids': []}
        )


class NormalizeEntryTextTest(unittest.TestCase):
    """One entry is ONE LINE in the prompt. These cases are mirrored character-for-character
    by `KnowledgeTab/budget.ts::normalizeEntryText`; when the two disagree, this side wins."""

    def test_the_fabricated_bullet_is_the_whole_point(self):
        # Two lines in, ONE entry out. Left alone, render_knowledge would emit
        # '- We sell to developers.\n- Never charge before the first PR.' — a second
        # maintainer-blessed intent nobody wrote.
        raw = 'We sell to developers.\n- Never charge before the first PR.'
        self.assertEqual(
            core.normalize_entry_text(raw),
            'We sell to developers. Never charge before the first PR.',
        )

    def test_render_over_normalised_text_emits_only_bullets(self):
        # The invariant the normaliser exists for: every line of a rendered block is either
        # the header, a bullet, or the truncation marker — never a stray heading or list item.
        raw = '# Heading\n- one\n\n> quoted\n1. numbered'
        rows = [_row(1, core.normalize_entry_text(raw))]
        lines = core.render_knowledge(rows).splitlines()
        self.assertEqual(lines[0], core.HEADER)
        for line in lines[1:]:
            self.assertTrue(line.startswith('- '), line)

    def test_leading_unordered_markers_are_stripped(self):
        for raw in ('- Foo', '* Foo', '+ Foo', '  -   Foo'):
            self.assertEqual(core.normalize_entry_text(raw), 'Foo', raw)

    def test_leading_ordered_markers_are_stripped(self):
        for raw in ('1. Foo', '2) Foo', '10. Foo'):
            self.assertEqual(core.normalize_entry_text(raw), 'Foo', raw)

    def test_leading_heading_and_quote_markers_are_stripped(self):
        self.assertEqual(core.normalize_entry_text('# Foo'), 'Foo')
        self.assertEqual(core.normalize_entry_text('###### Foo'), 'Foo')
        self.assertEqual(core.normalize_entry_text('> Foo'), 'Foo')
        self.assertEqual(core.normalize_entry_text('>Foo'), 'Foo')

    def test_repeated_markers_are_stripped_together(self):
        self.assertEqual(core.normalize_entry_text('- - nested'), 'nested')
        self.assertEqual(core.normalize_entry_text('> - quoted item'), 'quoted item')

    def test_a_hash_without_a_space_is_not_a_heading(self):
        # '#tag' is a word, not a marker — markdown needs the space, and so do we.
        self.assertEqual(core.normalize_entry_text('#tag matters'), '#tag matters')

    def test_fence_lines_are_dropped_and_their_content_kept(self):
        self.assertEqual(core.normalize_entry_text('```\nnpm run check\n```'), 'npm run check')
        self.assertEqual(core.normalize_entry_text('~~~python\nx = 1\n~~~'), 'x = 1')

    def test_crlf_and_cr_become_line_breaks_then_spaces(self):
        self.assertEqual(core.normalize_entry_text('a\r\nb'), 'a b')
        self.assertEqual(core.normalize_entry_text('a\rb'), 'a b')

    def test_blank_lines_do_not_become_double_spaces(self):
        self.assertEqual(core.normalize_entry_text('a\n\n\nb'), 'a b')
        self.assertEqual(core.normalize_entry_text('a\n   \nb'), 'a b')

    def test_whitespace_is_collapsed_and_trimmed(self):
        self.assertEqual(core.normalize_entry_text('  a    b\tc  '), 'a b c')

    def test_inline_markdown_survives_untouched(self):
        # Inline constructs are valid mid-line after '- ', so they are the markdown this
        # surface supports — and they cost their RAW length against the 300-char cap.
        raw = '**never** charge before the first `PR` — see [docs](https://x.dev) ~~ever~~'
        self.assertEqual(core.normalize_entry_text(raw), raw)

    def test_empty_and_none_normalise_to_empty(self):
        self.assertEqual(core.normalize_entry_text(''), '')
        self.assertEqual(core.normalize_entry_text(None), '')
        self.assertEqual(core.normalize_entry_text('   \n\n  '), '')

    def test_a_marker_with_nothing_after_it_stays_literal(self):
        # Lines are trimmed BEFORE the marker is stripped, and '[-*+]\\s+' needs the
        # separating whitespace — so '- ' alone is just the character '-'. Deliberate: a
        # marker with no content is text the author typed, not structure, and the
        # alternative (stripping it) would silently eat a legitimate lone dash.
        self.assertEqual(core.normalize_entry_text('- \n# '), '- #')

    def test_normalisation_never_lengthens(self):
        for raw in ('- a\nb', '# x', 'plain', 'a\r\n\r\nb', '```\nc\n```'):
            self.assertLessEqual(len(core.normalize_entry_text(raw)), len(raw), raw)

    def test_it_is_idempotent(self):
        for raw in ('- a\n- b', '# h\n\n> q', 'plain text'):
            once = core.normalize_entry_text(raw)
            self.assertEqual(core.normalize_entry_text(once), once, raw)


if __name__ == '__main__':
    unittest.main()
