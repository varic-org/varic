"""lessons_core — pure unit tests for the storage-free ReasoningBank core.

No Django, no DB, no fixtures: run with `python -m unittest lessons_core.tests.test_lessons_core`
from services/ (or via preflight). The cloud adapter's behavioral pins stay in the
services/backend/devtools/test_lessons_*.py family — these cover the extracted logic itself, so the
local SQLite adapter (docs/MEMORY_LOCAL_SPEC.md §S4) inherits a tested core.
"""

import unittest

import lessons_core as core


def _row(**kw):
    row = dict(
        agent='',
        kind='avoid',
        title='t',
        body='b',
        tags=[],
        path_globs=[],
        outcome='failure',
        confidence=0.5,
        created_at=0.0,
    )
    row.update(kw)
    return row


class ContentHashTest(unittest.TestCase):
    def test_golden_digest_is_frozen(self):
        """THE dedup key, pinned to a literal digest.

        Every other test here is RELATIVE — same inputs hash the same, different inputs
        hash differently — and all of them stay green if the joining separator changes.
        But this hash is stored in `content_hash` and matched against on every capture, in
        both homes: change the recipe and every lesson ever written silently stops
        deduping, its row unreachable rather than obviously broken. There is no migration
        for that, so the recipe is frozen, and a deliberate change means changing this
        literal and rehashing existing rows."""
        self.assertEqual(
            core.compute_content_hash('bughunter', 'avoid', 'my title', ['a', 'b']),
            'fec87b98702300129d73ed3f596eb47accc22cff5168c1539408a4fa281d1fab',
        )

    def test_normalized_and_tag_order_independent(self):
        self.assertEqual(
            core.compute_content_hash('Bughunter', 'Avoid', '  My Title ', ['B', 'a']),
            core.compute_content_hash('bughunter', 'avoid', 'my title', ['a', 'b']),
        )

    def test_none_args_do_not_raise(self):
        self.assertEqual(len(core.compute_content_hash(None, None, None, None)), 64)

    def test_distinct_titles_distinct_hash(self):
        self.assertNotEqual(
            core.compute_content_hash('a', 'avoid', 'x', []),
            core.compute_content_hash('a', 'avoid', 'y', []),
        )

    def test_tag_set_change_changes_hash(self):
        self.assertNotEqual(
            core.compute_content_hash('a', 'avoid', 'x', ['p']),
            core.compute_content_hash('a', 'avoid', 'x', ['p', 'q']),
        )


class RenderLessonsTest(unittest.TestCase):
    def test_empty_renders_empty_string(self):
        self.assertEqual(core.render_lessons([]), '')
        self.assertEqual(core.render_lessons(None), '')

    def test_line_format(self):
        out = core.render_lessons([_row(kind='avoid', agent='bughunter', title='T', body='B')])
        self.assertEqual(out, '- [avoid|bughunter] T — B')

    def test_global_agent_renders_as_general(self):
        self.assertIn('general', core.render_lessons([_row(agent='')]))

    def test_body_truncated_at_240(self):
        out = core.render_lessons([_row(body='y' * 1000)])
        self.assertIn('…', out)
        self.assertLess(len(out), 300)

    def test_hard_cap_at_4000(self):
        rows = [_row(title='title %d' % i, body='x' * 500) for i in range(100)]
        self.assertLessEqual(len(core.render_lessons(rows)), 4000)


class RankLessonsTest(unittest.TestCase):
    def _titles(self, rows, **kw):
        return [r['title'] for r in core.rank_lessons(rows, **kw)]

    def test_limit_respected(self):
        rows = [_row(title='t%d' % i) for i in range(10)]
        self.assertEqual(len(core.rank_lessons(rows, limit=3)), 3)

    def test_kind_filter_is_exact_equality(self):
        rows = [_row(title='avoidme', kind='avoid'), _row(title='factme', kind='fact')]
        self.assertEqual(self._titles(rows, kind='fact'), ['factme'])
        self.assertEqual(self._titles(rows, kind='FACT'), [])

    def test_tag_overlap_outranks_confidence(self):
        rows = [
            _row(title='irrelevant', confidence=0.99, tags=['unrelated']),
            _row(title='relevant', confidence=0.1, tags=['queue']),
        ]
        self.assertEqual(self._titles(rows, tags=['queue', 'races'])[0], 'relevant')

    def test_tag_match_is_case_insensitive(self):
        rows = [
            _row(title='hi', confidence=0.99),
            _row(title='tagged', confidence=0.1, tags=['Queue']),
        ]
        self.assertEqual(self._titles(rows, tags=['QUEUE'])[0], 'tagged')

    def test_path_glob_fnmatch_counts(self):
        rows = [
            _row(title='no_path', confidence=0.99, path_globs=['docs/*.md']),
            _row(title='glob_hit', confidence=0.1, path_globs=['services/runner/*.py']),
        ]
        self.assertEqual(self._titles(rows, paths=['services/runner/main.py'])[0], 'glob_hit')

    def test_path_substring_counts(self):
        rows = [
            _row(title='off', confidence=0.99, path_globs=['totally/elsewhere']),
            _row(title='substr', confidence=0.1, path_globs=['runner']),
        ]
        self.assertEqual(self._titles(rows, paths=['services/runner/main.py'])[0], 'substr')

    def test_combined_tag_and_path_relevance_sum(self):
        rows = [
            _row(title='one_signal', confidence=0.9, tags=['queue'], path_globs=['nope/x.py']),
            _row(
                title='two_signals',
                confidence=0.1,
                tags=['queue'],
                path_globs=['services/runner/main.py'],
            ),
        ]
        self.assertEqual(
            self._titles(rows, tags=['queue'], paths=['services/runner/main.py'])[0], 'two_signals'
        )

    def test_agent_match_or_global_before_other_agent(self):
        rows = [
            _row(title='other_agent', agent='codezilla', confidence=0.9),
            _row(title='matched', agent='bughunter', confidence=0.5),
            _row(title='global', agent='', confidence=0.5),
        ]
        ranked = self._titles(rows, agent='bughunter')
        self.assertEqual(ranked[-1], 'other_agent')
        self.assertEqual(sorted(ranked[:2]), ['global', 'matched'])

    def test_relevance_beats_agent_match(self):
        rows = [
            _row(title='agent_failure_hi', agent='bughunter', confidence=0.95, tags=['x']),
            _row(
                title='global_relevant',
                agent='',
                outcome='success',
                confidence=0.05,
                tags=['queue'],
            ),
        ]
        self.assertEqual(
            self._titles(rows, agent='bughunter', tags=['queue'])[0], 'global_relevant'
        )

    def test_confidence_outranks_failure_first(self):
        rows = [
            _row(title='success', agent='bughunter', outcome='success', confidence=0.99),
            _row(title='failure', agent='bughunter', outcome='failure', confidence=0.1),
        ]
        self.assertEqual(self._titles(rows, agent='bughunter')[0], 'success')

    def test_failure_wins_tiebreak_at_equal_confidence(self):
        rows = [
            _row(title='success', outcome='success', confidence=0.5),
            _row(title='failure', outcome='failure', confidence=0.5),
        ]
        self.assertEqual(self._titles(rows)[0], 'failure')

    def test_recency_is_the_last_key(self):
        rows = [
            _row(title='old_high', confidence=0.9, created_at=100.0),
            _row(title='new_high', confidence=0.9, created_at=200.0),
            _row(title='low', confidence=0.2, created_at=300.0),
        ]
        self.assertEqual(self._titles(rows), ['new_high', 'old_high', 'low'])

    def test_none_tags_and_globs_do_not_raise(self):
        rows = [_row(title='nullish', tags=None, path_globs=None)]
        self.assertEqual(self._titles(rows, tags=['q'], paths=['a/b.py']), ['nullish'])

    def test_none_and_blank_hints_are_ignored(self):
        rows = [_row(title='hit', path_globs=['x'])]
        self.assertEqual(self._titles(rows, tags=['', None, 'q'], paths=['services/x.py']), ['hit'])

    def test_returns_the_same_dict_objects_with_extra_keys(self):
        a = _row(title='a', confidence=0.9)
        a['obj'] = object()
        out = core.rank_lessons([a])
        self.assertIs(out[0], a)
        self.assertIs(out[0]['obj'], a['obj'])

    def test_empty_rows_is_empty_list(self):
        self.assertEqual(core.rank_lessons([]), [])


class DecideUpsertTest(unittest.TestCase):
    def _existing(self, **kw):
        base = dict(confidence=0.5, miss_count=0, status='active', body='short')
        base.update(kw)
        return base

    def test_no_existing_is_create(self):
        d = core.decide_upsert(None, recalled=False, body='x')
        self.assertEqual(d.action, core.CREATE)
        self.assertEqual(d.updates, {})
        self.assertFalse(d.stamp_recurred)

    def test_recalled_decays_and_stamps(self):
        d = core.decide_upsert(self._existing(confidence=0.5), recalled=True, body='short')
        self.assertEqual(d.action, core.DECAY)
        self.assertAlmostEqual(d.updates['confidence'], 0.3, places=6)
        self.assertEqual(d.updates['miss_count'], 1)
        self.assertEqual(d.updates['status'], 'active')
        self.assertTrue(d.stamp_recurred)

    def test_second_strike_retires(self):
        d = core.decide_upsert(self._existing(confidence=0.3, miss_count=1), recalled=True)
        self.assertAlmostEqual(d.updates['confidence'], 0.1, places=6)
        self.assertEqual(d.updates['miss_count'], 2)
        self.assertEqual(d.updates['status'], core.STATUS_RETIRED)

    def test_confidence_floors_at_zero(self):
        d = core.decide_upsert(self._existing(confidence=0.05), recalled=True)
        self.assertAlmostEqual(d.updates['confidence'], 0.0, places=6)
        self.assertGreaterEqual(d.updates['confidence'], 0.0)
        self.assertEqual(d.updates['status'], core.STATUS_RETIRED)

    def test_not_recalled_longer_body_refreshes(self):
        d = core.decide_upsert(
            self._existing(body='short'), recalled=False, body='a much longer body'
        )
        self.assertEqual(d.action, core.REFRESH_BODY)
        self.assertEqual(d.updates, {'body': 'a much longer body'})
        self.assertFalse(d.stamp_recurred)

    def test_not_recalled_shorter_body_is_noop(self):
        d = core.decide_upsert(self._existing(body='short'), recalled=False, body='hi')
        self.assertEqual(d.action, core.NOOP)
        self.assertEqual(d.updates, {})

    def test_not_recalled_equal_length_body_is_noop(self):
        d = core.decide_upsert(self._existing(body='short'), recalled=False, body='sh0rt')
        self.assertEqual(d.action, core.NOOP)

    def test_not_recalled_never_moves_confidence_or_miss(self):
        d = core.decide_upsert(
            self._existing(confidence=0.2), recalled=False, body='a much longer body'
        )
        self.assertNotIn('confidence', d.updates)
        self.assertNotIn('miss_count', d.updates)

    def test_constants_are_the_pinned_numbers(self):
        self.assertAlmostEqual(core.CONFIDENCE_HELPED, 0.1)
        self.assertAlmostEqual(core.CONFIDENCE_DECAY, 0.2)
        self.assertAlmostEqual(core.RETIRE_FLOOR, 0.15)
        self.assertAlmostEqual(core.DEFAULT_CONFIDENCE, 0.5)


class AssembleStatsTest(unittest.TestCase):
    """The insights payload is built HERE by both adapters (Django aggregate + SQLite
    SUM/CASE), so the shape and the two derived ratios can only be got wrong once."""

    def _stats(self, **kw):
        base = dict(
            active=0,
            retired=0,
            total=0,
            avg_confidence=None,
            hit_total=None,
            helped_total=None,
            miss_total=None,
            avoid=0,
            prefer=0,
            fact=0,
            created_last_7d=0,
            created_last_30d=0,
            top_lessons=None,
        )
        base.update(kw)
        return core.assemble_stats(**base)

    def test_key_set_is_exactly_STATS_KEYS(self):
        self.assertEqual(set(self._stats()), set(core.STATS_KEYS))

    def test_none_aggregates_become_zeros(self):
        """An empty table hands SQL/ORM back NULL, not 0 — both adapters rely on this."""
        s = self._stats()
        self.assertEqual(s['hit_total'], 0)
        self.assertEqual(s['helped_total'], 0)
        self.assertEqual(s['miss_total'], 0)
        self.assertEqual(s['avg_confidence'], 0.0)
        self.assertEqual(s['top_lessons'], [])

    def test_ratios(self):
        s = self._stats(hit_total=10, helped_total=4, miss_total=2)
        self.assertAlmostEqual(s['usefulness'], 0.4)
        self.assertAlmostEqual(s['recurred_rate'], 0.2)

    def test_zero_hits_never_divides_by_zero(self):
        s = self._stats(hit_total=0, helped_total=3, miss_total=3)
        self.assertEqual(s['usefulness'], 0.0)
        self.assertEqual(s['recurred_rate'], 0.0)

    def test_by_kind_is_nested(self):
        s = self._stats(avoid=1, prefer=2, fact=3)
        self.assertEqual(s['by_kind'], {'avoid': 1, 'prefer': 2, 'fact': 3})

    def test_top_lessons_is_copied_not_aliased(self):
        rows = [{'title': 't'}]
        s = self._stats(top_lessons=rows)
        s['top_lessons'].append({'title': 'x'})
        self.assertEqual(len(rows), 1)


if __name__ == '__main__':
    unittest.main()
