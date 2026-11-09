"""The outcome channel's parsers (EVIDENCE_THROUGH_PLAN §4, runner half).

Trailer attribution (`Varic-Mark: <key>` — the trailer, never the commit ordinal),
the agent's `VARIC-MARK-RESULT: <key> could_not_place — <reason>` lines (em dash, en
dash or hyphen, any whitespace, and codex's JSON-escaped transcript shape), the
placed-wins merge, and `collect`'s two promises: [] for a non-envelope batch, and []
— never an exception — when anything inside fails.

Run:
    cd services && python3 -m unittest runner.tests.test_mark_results
"""

import unittest
from unittest import mock

from runner import main, mark_results

SEP = '\x1f'


def _log(*commits):
    """git log --format='%H%n%B%x1f' output for (sha, body) pairs."""
    return ''.join(f'{sha}\n{body}\n{SEP}' for sha, body in commits)


class TrailerParsingTest(unittest.TestCase):
    def test_a_trailered_commit_becomes_a_placed_result(self):
        out = mark_results.parse_trailer_commits(
            _log(('abc123', 'fix: widen the card\n\nVaric-Mark: e_2'))
        )
        self.assertEqual(out, [{'key': 'e_2', 'outcome': 'placed', 'sha': 'abc123'}])

    def test_first_trailer_per_key_wins(self):
        out = mark_results.parse_trailer_commits(
            _log(
                ('aaa111', 'first\n\nVaric-Mark: e_1'),
                ('bbb222', 'second (amends the same mark)\n\nVaric-Mark: e_1'),
            )
        )
        self.assertEqual(out, [{'key': 'e_1', 'outcome': 'placed', 'sha': 'aaa111'}])

    def test_marks_keep_commit_order_and_untrailered_commits_are_noted_not_counted(self):
        with mock.patch('builtins.print') as fake_print:
            out = mark_results.parse_trailer_commits(
                _log(
                    ('aaa111', 'one\n\nVaric-Mark: e_1'),
                    ('ccc333', 'a tidy-up commit with no trailer at all'),
                    ('bbb222', 'two\n\nVaric-Mark: e_2'),
                )
            )
        self.assertEqual([r['key'] for r in out], ['e_1', 'e_2'])
        logged = ' '.join(str(c) for c in fake_print.call_args_list)
        self.assertIn('ccc333'[:12], logged)
        self.assertIn('no', logged)

    def test_the_trailer_must_sit_on_its_own_line(self):
        # An inline mention is prose, not attribution.
        out = mark_results.parse_trailer_commits(
            _log(('abc123', 'mentioning that Varic-Mark: e_1 is the trailer format'))
        )
        self.assertEqual(out, [])

    def test_indented_trailer_and_surrounding_whitespace_are_tolerated(self):
        out = mark_results.parse_trailer_commits(_log(('abc123', 'x\n\n  Varic-Mark:  e_1  ')))
        self.assertEqual(out[0]['key'], 'e_1')

    def test_empty_and_garbage_input_answer_empty(self):
        self.assertEqual(mark_results.parse_trailer_commits(''), [])
        self.assertEqual(mark_results.parse_trailer_commits('\n\x1f\n'), [])


class ResultLineParsingTest(unittest.TestCase):
    def test_the_canonical_em_dash_line(self):
        out = mark_results.parse_result_lines(
            'VARIC-MARK-RESULT: e_3 could_not_place — no matching text in the repo'
        )
        self.assertEqual(
            out,
            [
                {
                    'key': 'e_3',
                    'outcome': 'could_not_place',
                    'reason': 'no matching text in the repo',
                }
            ],
        )

    def test_hyphen_and_en_dash_separators_are_tolerated(self):
        for sep in ('-', '--', '–'):
            out = mark_results.parse_result_lines(
                f'VARIC-MARK-RESULT: e_1 could_not_place {sep} because reasons'
            )
            self.assertEqual(out[0]['reason'], 'because reasons', f'sep {sep!r}')

    def test_extra_whitespace_everywhere_is_tolerated(self):
        out = mark_results.parse_result_lines(
            'VARIC-MARK-RESULT:   e_1   could_not_place   —   spaced   out  '
        )
        self.assertEqual(out[0]['key'], 'e_1')
        self.assertEqual(out[0]['reason'], 'spaced out')

    def test_a_missing_reason_is_an_empty_reason_not_a_miss(self):
        out = mark_results.parse_result_lines('VARIC-MARK-RESULT: e_1 could_not_place')
        self.assertEqual(out, [{'key': 'e_1', 'outcome': 'could_not_place', 'reason': ''}])

    def test_first_report_per_key_wins(self):
        out = mark_results.parse_result_lines(
            'VARIC-MARK-RESULT: e_1 could_not_place — first\n'
            'VARIC-MARK-RESULT: e_1 could_not_place — second\n'
        )
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['reason'], 'first')

    def test_a_json_escaped_transcript_line_is_still_seen(self):
        # codex: the agent text is a VALUE inside a JSONL event, newlines escaped.
        line = (
            '{"item":{"type":"agent_message","text":'
            '"done.\\nVARIC-MARK-RESULT: e_2 could_not_place \\u2014 ambiguous target"}}'
        )
        out = mark_results.parse_result_lines(line)
        self.assertEqual(out[0]['key'], 'e_2')
        self.assertEqual(out[0]['reason'], 'ambiguous target')

    def test_other_outcome_words_do_not_parse(self):
        self.assertEqual(
            mark_results.parse_result_lines('VARIC-MARK-RESULT: e_1 placed — nope'), []
        )


class MergeTest(unittest.TestCase):
    def test_placed_wins_over_could_not_place_for_the_same_key(self):
        placed = [{'key': 'e_1', 'outcome': 'placed', 'sha': 'abc'}]
        could = [
            {'key': 'e_1', 'outcome': 'could_not_place', 'reason': 'lies'},
            {'key': 'e_2', 'outcome': 'could_not_place', 'reason': 'true'},
        ]
        out = mark_results.merge(placed, could)
        self.assertEqual(
            out,
            [
                {'key': 'e_1', 'outcome': 'placed', 'sha': 'abc'},
                {'key': 'e_2', 'outcome': 'could_not_place', 'reason': 'true'},
            ],
        )


class CollectTest(unittest.TestCase):
    def test_a_non_envelope_batch_collects_nothing_and_runs_no_git(self):
        with mock.patch.object(main, '_git') as fake_git:
            out = mark_results.collect('main', 'feat/x', ['S19-001'], {}, '')
        self.assertEqual(out, [])
        fake_git.assert_not_called()

    def test_an_envelope_batch_merges_trailers_and_result_lines(self):
        res = mock.Mock(returncode=0, stdout=_log(('abc123', 'x\n\nVaric-Mark: e_1')), stderr='')
        logs = {'EXT-bld_1': 'VARIC-MARK-RESULT: e_2 could_not_place — no target'}
        with mock.patch.object(main, '_git', return_value=res) as fake_git:
            out = mark_results.collect('main', 'runner/stream-9', ['EXT-bld_1'], logs, '')
        fake_git.assert_called_once()
        self.assertIn('main..runner/stream-9', fake_git.call_args[0][0])
        self.assertEqual(
            out,
            [
                {'key': 'e_1', 'outcome': 'placed', 'sha': 'abc123'},
                {'key': 'e_2', 'outcome': 'could_not_place', 'reason': 'no target'},
            ],
        )

    def test_the_legacy_fallback_log_is_read_too(self):
        res = mock.Mock(returncode=0, stdout='', stderr='')
        with mock.patch.object(main, '_git', return_value=res):
            out = mark_results.collect(
                'main', 'b', ['EXT-bld_1'], {}, 'VARIC-MARK-RESULT: e_9 could_not_place — x'
            )
        self.assertEqual(out[0]['key'], 'e_9')

    def test_a_failed_git_log_still_reports_the_result_lines(self):
        res = mock.Mock(returncode=128, stdout='', stderr='bad ref')
        logs = {'EXT-bld_1': 'VARIC-MARK-RESULT: e_1 could_not_place — y'}
        with mock.patch.object(main, '_git', return_value=res):
            out = mark_results.collect('main', 'gone', ['EXT-bld_1'], logs, '')
        self.assertEqual(out[0]['outcome'], 'could_not_place')

    def test_collection_failure_never_raises(self):
        with mock.patch.object(main, '_git', side_effect=RuntimeError('boom')):
            out = mark_results.collect('main', 'b', ['EXT-bld_1'], {}, '')
        self.assertEqual(out, [])


if __name__ == '__main__':
    unittest.main()
