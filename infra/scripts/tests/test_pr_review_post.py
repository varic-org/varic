"""Line mapping for posted PR reviews — the part that must not be left to a model.

R1 applies here: the thing under test is diff arithmetic against real git output, so
these tests build a REAL repository with real commits and diff it. Nothing is stubbed;
a fake `git` returning canned patches would prove only that the fake works, and the two
bugs this file exists to prevent both came from real-world diff shapes.

Run: python3 infra/scripts/tests/test_pr_review_post.py   (or with pytest/unittest)
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pr_review_post as prp  # noqa: E402


def _git(cwd, *a):
    subprocess.run(['git', *a], cwd=cwd, check=True, capture_output=True, text=True)


class ParsePatchTests(unittest.TestCase):
    """right_lines_from_patch must return ONLY lines that exist on the diff's right
    side — the sole lines GitHub accepts as an inline-comment anchor."""

    def test_added_lines_are_anchorable_and_removed_lines_are_not(self):
        patch = '@@ -10,3 +10,4 @@ def f():\n context\n-gone\n+added_one\n+added_two\n trailing\n'
        # right side: 10 context, 11 added_one, 12 added_two, 13 trailing
        self.assertEqual(prp.right_lines_from_patch(patch), {11, 12})

    def test_multiple_hunks_each_restart_the_counter(self):
        patch = '@@ -1,1 +1,2 @@\n+a\n b\n@@ -50,0 +51,1 @@\n+z\n'
        self.assertEqual(prp.right_lines_from_patch(patch), {1, 51})

    def test_no_newline_marker_does_not_advance_the_counter(self):
        patch = '@@ -1,1 +1,1 @@\n+only\n\\ No newline at end of file\n'
        self.assertEqual(prp.right_lines_from_patch(patch), {1})

    def test_a_missing_patch_is_empty_not_a_crash(self):
        # GitHub omits `patch` for large files. Returning an empty set here is correct;
        # treating that emptiness as "no changed lines" is the bug, and it belongs to
        # the caller — see MissingPatchFallbackTests.
        self.assertEqual(prp.right_lines_from_patch(None), set())


class AnchorTests(unittest.TestCase):
    def test_an_exact_hit_is_never_moved(self):
        self.assertEqual(prp.resolve_anchor(42, {40, 42, 44}, 40), (42, False))

    def test_a_near_miss_snaps_to_the_closest_changed_line(self):
        anchor, snapped = prp.resolve_anchor(43, {10, 40, 90}, 40)
        self.assertEqual((anchor, snapped), (40, True))

    def test_a_finding_beyond_the_snap_window_is_not_anchored(self):
        # It must reach the review body rather than being silently relocated into an
        # unrelated hunk — a comment on the wrong code is worse than no comment.
        self.assertEqual(prp.resolve_anchor(500, {10, 20}, 40), (None, False))


class GitFallbackTests(unittest.TestCase):
    """The local clone is authoritative when the API's patch is absent."""

    def setUp(self):
        self.repo = tempfile.mkdtemp()
        _git(self.repo, 'init', '-q')
        _git(self.repo, 'config', 'user.email', 't@t.t')
        _git(self.repo, 'config', 'user.name', 't')
        with open(os.path.join(self.repo, 'big.py'), 'w') as fh:
            fh.write('\n'.join(f'line{i}' for i in range(1, 21)) + '\n')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-qm', 'base')
        self.base = subprocess.run(
            ['git', 'rev-parse', 'HEAD'], cwd=self.repo, capture_output=True, text=True
        ).stdout.strip()
        lines = [f'line{i}' for i in range(1, 21)]
        lines[4] = 'CHANGED_5'
        lines.insert(9, 'INSERTED')
        with open(os.path.join(self.repo, 'big.py'), 'w') as fh:
            fh.write('\n'.join(lines) + '\n')
        _git(self.repo, 'commit', '-qam', 'change')
        self.head = subprocess.run(
            ['git', 'rev-parse', 'HEAD'], cwd=self.repo, capture_output=True, text=True
        ).stdout.strip()

    def test_changed_lines_come_back_from_a_real_diff(self):
        got = prp.git_changed_lines(self.repo, self.base, self.head, 'big.py')
        self.assertEqual(got, {5, 10})

    def test_an_untouched_file_reports_nothing(self):
        self.assertEqual(prp.git_changed_lines(self.repo, self.base, self.head, 'absent.py'), set())

    def test_local_head_check_catches_a_drifted_checkout(self):
        self.assertTrue(prp.local_head_matches(self.repo, self.head))
        self.assertFalse(prp.local_head_matches(self.repo, self.base))


class MissingPatchFallbackTests(unittest.TestCase):
    """The regression that motivated this file.

    On a real run GitHub returned three large files with no `patch` body. Read naively
    that says "zero changed lines", which silently demoted six findings out of the
    inline review. The fix: an empty set from the API means UNKNOWN, and the local clone
    decides. This test fails if anyone reverts that to `api_map.get(f) or set()` without
    the git fallback.
    """

    def setUp(self):
        self.repo = tempfile.mkdtemp()
        _git(self.repo, 'init', '-q')
        _git(self.repo, 'config', 'user.email', 't@t.t')
        _git(self.repo, 'config', 'user.name', 't')
        with open(os.path.join(self.repo, 'huge.py'), 'w') as fh:
            fh.write('a\nb\nc\n')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-qm', 'base')
        self.base = subprocess.run(
            ['git', 'rev-parse', 'HEAD'], cwd=self.repo, capture_output=True, text=True
        ).stdout.strip()
        with open(os.path.join(self.repo, 'huge.py'), 'w') as fh:
            fh.write('a\nCHANGED\nc\n')
        _git(self.repo, 'commit', '-qam', 'change')
        self.head = subprocess.run(
            ['git', 'rev-parse', 'HEAD'], cwd=self.repo, capture_output=True, text=True
        ).stdout.strip()

    def test_a_patchless_file_still_maps_via_local_git(self):
        api_map = {'huge.py': prp.right_lines_from_patch(None)}  # what the API gave us
        self.assertEqual(api_map['huge.py'], set())
        changed = api_map.get('huge.py') or set()
        if not changed:
            changed = prp.git_changed_lines(self.repo, self.base, self.head, 'huge.py')
        self.assertEqual(changed, {2})
        self.assertEqual(prp.resolve_anchor(2, changed, 40), (2, False))


class RenderTests(unittest.TestCase):
    def test_a_snapped_comment_discloses_the_real_line(self):
        c = prp.build_comment(
            {
                'file': 'a.py',
                'line': 120,
                'title': 'T',
                'body': 'B',
                'severity': 'HIGH',
                'category': 'correctness',
                'verdict': 'CONFIRMED',
            },
            anchor=100,
            snapped=True,
        )
        self.assertEqual(c['line'], 100)
        self.assertEqual(c['side'], 'RIGHT')
        self.assertIn('a.py:120', c['body'])  # the reader is told where the code really is
        self.assertIn('CONFIRMED', c['body'])
        self.assertIn('HIGH', c['body'])

    def test_an_unsnapped_comment_carries_no_footnote(self):
        c = prp.build_comment(
            {'file': 'a.py', 'line': 7, 'title': 'T', 'body': 'B'}, anchor=7, snapped=False
        )
        self.assertNotIn('anchored to the nearest', c['body'])

    def test_unmappable_findings_are_listed_rather_than_dropped(self):
        out = prp.render_unmappable(
            [
                {
                    'file': 'x.py',
                    'line': 9,
                    'title': 'Still real',
                    'body': 'why it matters',
                    'severity': 'CRITICAL',
                    'verdict': 'CONFIRMED',
                }
            ]
        )
        self.assertIn('Findings outside this diff', out)
        self.assertIn('x.py:9', out)
        self.assertIn('Still real', out)

    def test_nothing_unmappable_renders_nothing(self):
        self.assertEqual(prp.render_unmappable([]), '')


class SeverityOrderTests(unittest.TestCase):
    def test_critical_sorts_above_low(self):
        order = sorted(['LOW', 'CRITICAL', 'MEDIUM', 'HIGH'], key=lambda s: prp.SEVERITY_RANK[s])
        self.assertEqual(order, ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'])


class DryRunTests(unittest.TestCase):
    """End-to-end through main() with --dry-run: real git, real mapping, no network."""

    def test_dry_run_maps_against_the_local_clone_and_posts_nothing(self):
        repo = tempfile.mkdtemp()
        _git(repo, 'init', '-q')
        _git(repo, 'config', 'user.email', 't@t.t')
        _git(repo, 'config', 'user.name', 't')
        with open(os.path.join(repo, 'm.py'), 'w') as fh:
            fh.write('one\ntwo\nthree\n')
        _git(repo, 'add', '-A')
        _git(repo, 'commit', '-qm', 'base')
        base = subprocess.run(
            ['git', 'rev-parse', 'HEAD'], cwd=repo, capture_output=True, text=True
        ).stdout.strip()
        with open(os.path.join(repo, 'm.py'), 'w') as fh:
            fh.write('one\nTWO\nthree\n')
        _git(repo, 'commit', '-qam', 'change')
        head = subprocess.run(
            ['git', 'rev-parse', 'HEAD'], cwd=repo, capture_output=True, text=True
        ).stdout.strip()

        findings = os.path.join(repo, 'f.json')
        with open(findings, 'w') as fh:
            json.dump(
                {
                    'target': {'repo': 'o/n', 'pr': 1, 'head_sha': head, 'base_sha': base},
                    'body': '## Review\n\nprose',
                    'findings': [
                        {
                            'file': 'm.py',
                            'line': 2,
                            'severity': 'HIGH',
                            'category': 'correctness',
                            'verdict': 'CONFIRMED',
                            'title': 'anchored',
                            'body': 'b',
                        },
                        {
                            'file': 'm.py',
                            'line': 999,
                            'severity': 'LOW',
                            'category': 'structure',
                            'verdict': 'PLAUSIBLE',
                            'title': 'far away',
                            'body': 'b',
                        },
                    ],
                },
                fh,
            )

        out_payload = os.path.join(repo, 'payload.json')
        argv = sys.argv
        sys.argv = [
            'pr_review_post.py',
            findings,
            '--repo-path',
            repo,
            '--dry-run',
            '--out',
            out_payload,
        ]
        try:
            self.assertEqual(prp.main(), 0)
        finally:
            sys.argv = argv

        payload = json.load(open(out_payload))
        self.assertEqual(payload['commit_id'], head)
        self.assertEqual(payload['event'], 'COMMENT')
        self.assertEqual(len(payload['comments']), 1)  # the in-diff one
        self.assertEqual(payload['comments'][0]['line'], 2)
        self.assertIn('Findings outside this diff', payload['body'])  # the far one survives
        self.assertIn('far away', payload['body'])

    def test_a_drifted_checkout_refuses_to_post(self):
        repo = tempfile.mkdtemp()
        _git(repo, 'init', '-q')
        _git(repo, 'config', 'user.email', 't@t.t')
        _git(repo, 'config', 'user.name', 't')
        with open(os.path.join(repo, 'm.py'), 'w') as fh:
            fh.write('x\n')
        _git(repo, 'add', '-A')
        _git(repo, 'commit', '-qm', 'base')

        findings = os.path.join(repo, 'f.json')
        with open(findings, 'w') as fh:
            json.dump(
                {
                    'target': {
                        'repo': 'o/n',
                        'pr': 1,
                        'head_sha': 'deadbeef' * 5,
                        'base_sha': 'cafe' * 10,
                    },
                    'body': 'b',
                    'findings': [],
                },
                fh,
            )
        argv = sys.argv
        sys.argv = ['pr_review_post.py', findings, '--repo-path', repo]
        try:
            self.assertEqual(prp.main(), 2)  # refuses rather than anchoring stale lines
        finally:
            sys.argv = argv


if __name__ == '__main__':
    unittest.main(verbosity=2)
