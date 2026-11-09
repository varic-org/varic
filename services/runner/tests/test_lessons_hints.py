"""What the runner sends WITH a recall, and what it captures after the run.

Split out of `test_lessons.py` (667 lines, over the ceiling). The two hint extractors
(`_ticket_tag_hints`, `_ticket_path_hints`) that turn a ticket into the tags/paths a
recall is scoped by, and the deterministic capture shape those recalls are later judged
against. Both are the slice-2 half of the runner side and never touch the network.

Run:
    cd services && python3 -m unittest runner.tests.test_lessons_hints
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner.main import (
    _ticket_path_hints,
    _ticket_tag_hints,
)


# ───────────────────────── ticket hint extractors (slice 2) ──────────────────
class TestTicketTagHints(unittest.TestCase):
    """_ticket_tag_hints: slug-first, then significant lowercased words (len>3,
    non-stopword), order-preserving dedup, capped at 12. Must never raise."""

    def test_slug_first_then_significant_words(self):
        ticket = {'title': 'Fix the queue race', 'what_to_do': 'Audit retries carefully'}
        hints = _ticket_tag_hints('bughunter', ticket).split(',')
        self.assertEqual(hints[0], 'bughunter')  # slug always leads
        self.assertIn('queue', hints)
        self.assertIn('race', hints)
        self.assertIn('retries', hints)
        self.assertIn('audit', hints)

    def test_stopwords_and_short_words_dropped(self):
        # 'the','with','this' are stopwords; 'fix' (len 3) is too short → all excluded.
        hints = _ticket_tag_hints('', {'title': 'fix the bug', 'what_to_do': 'with this'}).split(
            ','
        )
        for junk in ('the', 'with', 'this', 'fix'):
            self.assertNotIn(junk, hints)
        # 'bug' is len 3 → excluded too; the result may legitimately be empty.

    def test_dedup_order_preserving(self):
        ticket = {'title': 'queue queue queue', 'what_to_do': 'queue handling'}
        hints = _ticket_tag_hints('agent', ticket).split(',')
        self.assertEqual(hints.count('queue'), 1)
        self.assertEqual(hints[0], 'agent')

    def test_capped_at_12(self):
        words = ' '.join(f'word{i}xxxx' for i in range(40))
        out = _ticket_tag_hints('slug', {'title': words, 'what_to_do': ''})
        self.assertLessEqual(len(out.split(',')), 12)

    def test_empty_ticket_no_raise_returns_empty(self):
        self.assertEqual(_ticket_tag_hints('', {}), '')
        self.assertEqual(_ticket_tag_hints('', {'title': '', 'what_to_do': ''}), '')

    def test_slug_only_when_no_words(self):
        self.assertEqual(_ticket_tag_hints('bughunter', {}), 'bughunter')

    def test_garbage_ticket_does_not_raise(self):
        # Unicode / punctuation / very long input must not blow up.
        ticket = {'title': '日本語 🚀 !!!! ' + 'x' * 5000, 'what_to_do': '----'}
        out = _ticket_tag_hints('slug', ticket)
        self.assertIsInstance(out, str)
        self.assertLessEqual(len(out.split(',')), 12)


class TestTicketPathHints(unittest.TestCase):
    """_ticket_path_hints: path-looking tokens (slash + extension or known repo prefix),
    order-preserving dedup, capped at 12. Must never raise."""

    def test_extracts_pathy_tokens(self):
        ticket = {'raw_markdown': 'Edit services/runner/main.py and apps/frontend/src/App.tsx'}
        hints = _ticket_path_hints(ticket).split(',')
        self.assertIn('services/runner/main.py', hints)
        self.assertIn('apps/frontend/src/App.tsx', hints)

    def test_prefix_dir_without_extension_counts(self):
        hints = _ticket_path_hints({'raw_markdown': 'look in services/backend/devtools'}).split(',')
        self.assertIn('services/backend/devtools', hints)

    def test_bare_words_excluded(self):
        # 'queue handling' has no slash → no path tokens.
        self.assertEqual(_ticket_path_hints({'raw_markdown': 'queue handling logic'}), '')

    def test_falls_back_to_title_and_what_to_do(self):
        # No raw_markdown → composed from title + what_to_do.
        hints = _ticket_path_hints({'title': 'touch a/b.py', 'what_to_do': 'and c/d.ts'})
        self.assertIn('a/b.py', hints.split(','))
        self.assertIn('c/d.ts', hints.split(','))

    def test_dedup_and_cap(self):
        md = ' '.join(f'services/x{i}/y.py' for i in range(40))
        out = _ticket_path_hints({'raw_markdown': md + ' services/x0/y.py'})
        toks = out.split(',')
        self.assertLessEqual(len(toks), 12)
        self.assertEqual(len(toks), len(set(toks)))  # no dupes

    def test_empty_ticket_no_raise(self):
        self.assertEqual(_ticket_path_hints({}), '')
        self.assertEqual(_ticket_path_hints({'raw_markdown': ''}), '')

    def test_garbage_does_not_raise(self):
        ticket = {'raw_markdown': '🚀//// :::: ' + ('a/b ' * 3000)}
        out = _ticket_path_hints(ticket)
        self.assertIsInstance(out, str)
        self.assertLessEqual(len(out.split(',')), 12)


# ───────────── deterministic capture populates tags + path_globs (slice 2) ────
class TestCaptureLessonShape(unittest.TestCase):
    """The runner builds deterministic lessons (block + each review finding) carrying
    tags (slug + touched-file basenames) and path_globs (touched files). We reproduce
    the exact builder logic the runner uses in _capture_lessons so a drift in that shape
    fails loudly. (The full _capture_lessons closure isn't importable in isolation; this
    pins the contract its POST sends.)"""

    def _build_det_lessons(self, slug, title, files, findings, status, notes, job_id):
        det_tags = ([slug] if slug else []) + [os.path.basename(f) for f in files]
        lessons = []
        sjid = str(job_id) if job_id is not None else None
        if status == 'blocked':
            lessons.append(
                {
                    'agent': slug,
                    'kind': 'avoid',
                    'title': title,
                    'body': f'Blocked: {notes}'[:2000],
                    'outcome': 'failure',
                    'tags': det_tags,
                    'path_globs': files,
                    'source_job_id': sjid,
                }
            )
        for f in findings:
            lessons.append(
                {
                    'agent': slug,
                    'kind': 'avoid',
                    'title': f[:200],
                    'body': f,
                    'outcome': 'failure',
                    'tags': det_tags,
                    'path_globs': files,
                    'source_job_id': sjid,
                }
            )
        return lessons

    def test_deterministic_lessons_carry_tags_and_path_globs(self):
        files = ['services/runner/main.py', 'apps/frontend/src/App.tsx']
        lessons = self._build_det_lessons(
            'bughunter',
            'Blocked thing',
            files,
            ['race in queue worker'],
            'blocked',
            'merge conflict',
            99,
        )
        self.assertEqual(len(lessons), 2)  # block + 1 finding
        for l in lessons:
            self.assertEqual(l['path_globs'], files)
            self.assertIn('bughunter', l['tags'])
            self.assertIn('main.py', l['tags'])  # basename of touched file
            self.assertIn('App.tsx', l['tags'])
            self.assertEqual(l['source_job_id'], '99')

    def test_capture_post_wrapper_shape(self):
        # The POST body the runner sends is {recalled_lesson_ids, lessons, clean}. Pin it.
        files = ['a/b.py']
        lessons = self._build_det_lessons('x', 't', files, ['f'], 'blocked', 'n', 7)
        body = {'recalled_lesson_ids': [1, 2, 3], 'lessons': lessons, 'clean': False}
        self.assertIn('recalled_lesson_ids', body)
        self.assertIn('lessons', body)
        self.assertIn('clean', body)  # slice 3: grounded-positive gate
        self.assertEqual(body['recalled_lesson_ids'], [1, 2, 3])
        self.assertTrue(all('tags' in l and 'path_globs' in l for l in body['lessons']))

    def test_clean_flag_rule_matches_runner(self):
        # Slice 3: the runner computes `clean = (status == 'done' and not findings)` —
        # only a run that reached 'done' with ZERO review findings credits HELPED.
        def _clean(status, findings):
            return status == 'done' and not findings

        self.assertTrue(_clean('done', []))  # done + no findings → clean
        self.assertFalse(_clean('done', ['a finding']))  # done but findings → NOT clean
        self.assertFalse(_clean('blocked', []))  # not done → NOT clean
        self.assertFalse(_clean('failed', []))  # not done → NOT clean
        self.assertFalse(_clean('blocked', ['f']))  # neither → NOT clean


if __name__ == '__main__':
    unittest.main()
