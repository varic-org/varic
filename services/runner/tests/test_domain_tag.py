"""_domain_tag — the computed, non-authoritative domain label stamped at completion.

Spec: docs/private/VERTICALS_TO_KNOWLEDGE_PLAN.md §2.3 (D4). Bucket the run's touched paths by
top-level monorepo dir; ≥2 buckets each holding ≥25% → 'mixed'; nothing recognisable → ''.
Pure function — paths in, tag out — so the contract is testable without a run.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner.main import _DOMAIN_BUCKETS, _domain_tag


class TestBuckets(unittest.TestCase):
    """Every bucket in the §2.3 table resolves, from a file inside it."""

    CASES = [
        ('apps/frontend/src/pages/DevToolsPage/index.tsx', 'frontend'),
        ('apps/desktop/main.js', 'desktop'),
        ('apps/control-panel/src/App.tsx', 'control-panel'),
        ('services/backend/devtools/api/__init__.py', 'backend'),
        ('services/runner/main.py', 'runner'),
        ('packages/ui/src/components/Button.tsx', 'packages'),
        ('packages/shared/src/types.ts', 'packages'),
        ('infra/scripts/release.sh', 'infra'),
        ('infra/nginx/site.conf.template', 'infra'),
        ('docs/INDEX.md', 'docs'),
    ]

    def test_each_bucket_from_one_file(self):
        for path, expected in self.CASES:
            self.assertEqual(_domain_tag([path]), expected, path)

    def test_every_documented_bucket_is_covered_by_this_test(self):
        """Guard against a bucket being added to main.py with no case here."""
        self.assertEqual({b for _, b in _DOMAIN_BUCKETS}, {e for _, e in self.CASES})

    def test_many_files_in_one_bucket_stay_that_bucket(self):
        paths = [f'apps/frontend/src/f{i}.tsx' for i in range(20)]
        self.assertEqual(_domain_tag(paths), 'frontend')

    def test_apps_prefix_does_not_swallow_a_more_specific_bucket(self):
        """'apps/desktop' must never be read as frontend and vice versa."""
        self.assertEqual(_domain_tag(['apps/desktop/test/x.js']), 'desktop')
        self.assertEqual(_domain_tag(['apps/control-panel/x.ts']), 'control-panel')


class TestMixedThreshold(unittest.TestCase):
    """≥2 buckets each ≥25% of the bucketed files → 'mixed'."""

    def test_even_split_is_mixed(self):
        self.assertEqual(_domain_tag(['apps/frontend/a.tsx', 'services/backend/b.py']), 'mixed')

    def test_three_way_split_is_mixed(self):
        self.assertEqual(
            _domain_tag(['apps/frontend/a.tsx', 'services/backend/b.py', 'docs/c.md']), 'mixed'
        )

    def test_exactly_25_percent_counts(self):
        """The threshold is inclusive: 1 of 4 is 25% and must tip the run into mixed."""
        paths = [
            'apps/frontend/a.tsx',
            'apps/frontend/b.tsx',
            'apps/frontend/c.tsx',
            'services/backend/d.py',
        ]
        self.assertEqual(_domain_tag(paths), 'mixed')

    def test_just_under_25_percent_does_not_count(self):
        """1 of 5 is 20% — one dominant bucket, so the label names it instead of 'mixed'."""
        paths = [f'apps/frontend/f{i}.tsx' for i in range(4)] + ['services/backend/d.py']
        self.assertEqual(_domain_tag(paths), 'frontend')

    def test_a_single_bucket_is_never_mixed_however_many_files(self):
        self.assertEqual(_domain_tag(['docs/a.md', 'docs/b.md', 'docs/c.md']), 'docs')

    def test_two_sub_threshold_buckets_yield_the_leader_not_mixed(self):
        """8 frontend + 1 backend + 1 docs: neither minor bucket reaches 25%."""
        paths = [f'apps/frontend/f{i}.tsx' for i in range(8)] + [
            'services/backend/b.py',
            'docs/c.md',
        ]
        self.assertEqual(_domain_tag(paths), 'frontend')

    def test_tie_below_threshold_is_resolved_by_name_not_input_order(self):
        """5 buckets at 20% each: no mixed, and the tag must not depend on path order."""
        paths = [
            'services/runner/a.py',
            'docs/b.md',
            'infra/c.sh',
            'packages/ui/d.ts',
            'apps/desktop/e.js',
        ]
        self.assertEqual(_domain_tag(paths), _domain_tag(list(reversed(paths))))
        self.assertEqual(_domain_tag(paths), 'desktop')


class TestUnknownAndEmpty(unittest.TestCase):
    def test_empty_input_is_empty_tag(self):
        self.assertEqual(_domain_tag([]), '')

    def test_none_input_is_empty_tag(self):
        """Callers pass a possibly-absent per-ticket file list — it must not raise."""
        self.assertEqual(_domain_tag(None), '')

    def test_unknown_paths_only_is_empty_tag(self):
        self.assertEqual(_domain_tag(['README.md', 'package.json', '.gitignore']), '')

    def test_paths_outside_the_monorepo_dirs_are_ignored_not_counted(self):
        """A customer repo's src/ is not a bucket; it must not dilute the real buckets
        into a false single-bucket verdict."""
        paths = [
            'src/app.js',
            'lib/util.js',
            'index.html',
            'apps/frontend/a.tsx',
            'services/backend/b.py',
        ]
        self.assertEqual(_domain_tag(paths), 'mixed')

    def test_unknown_top_level_dirs_named_like_buckets_do_not_match(self):
        self.assertEqual(_domain_tag(['appsomething/x.ts', 'servicesfoo/y.py']), '')

    def test_bare_bucket_dir_without_a_file_does_not_match(self):
        """'apps/frontend' with no trailing slash is a directory name, not a touched file."""
        self.assertEqual(_domain_tag(['apps/frontend']), '')

    def test_apps_root_file_is_not_a_bucket(self):
        self.assertEqual(_domain_tag(['apps/README.md']), '')


class TestPathNormalisation(unittest.TestCase):
    def test_leading_dot_slash_and_slash_are_stripped(self):
        self.assertEqual(_domain_tag(['./services/runner/main.py']), 'runner')
        self.assertEqual(_domain_tag(['/services/runner/main.py']), 'runner')

    def test_windows_separators_are_normalised(self):
        self.assertEqual(_domain_tag([r'apps\frontend\src\a.tsx']), 'frontend')

    def test_blank_and_none_entries_are_skipped(self):
        self.assertEqual(_domain_tag(['', None, 'docs/a.md']), 'docs')

    def test_non_string_entries_do_not_raise(self):
        self.assertEqual(_domain_tag([42, {'a': 1}, 'docs/a.md']), 'docs')

    def test_result_is_always_a_string_short_enough_for_the_column(self):
        """domain_tag is CharField(30) server-side — no bucket may overflow it."""
        for _, bucket in _DOMAIN_BUCKETS:
            self.assertLessEqual(len(bucket), 30, bucket)
        self.assertLessEqual(len('mixed'), 30)


if __name__ == '__main__':
    unittest.main()
