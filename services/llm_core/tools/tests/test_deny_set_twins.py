"""R107 "all copies agree": the deny sets that decide what a model can see.

Three modules carry an `_EXCLUDED_DIRS` frozenset: the grep copy, and the tree twin pair
declared as twins by their own file headers:

    services/llm_core/tools/__init__.py                                                        (grep)
    services/llm_core/prompts/__init__.py  ==  services/backend/devtools/prompts/__init__.py   (tree)

The grep copy serves BOTH planes -- desktop chat locally, cloud chat on the project's box (the
backend's own `devtools/tools/` went with the backend clone, PR14). The tree pair: the
orchestrator copy serves local chat, the backend copy the backend's fallback tree. A repo that
is half-visible depending on which one ran is the same defect class R107 exists for, one lane
further out — and nothing but this test keeps the pairs from drifting, since every suite that
covers this behaviour imports only the ORCHESTRATOR side.

The two PAIRS are deliberately NOT the same set: the tree additionally prunes vendored-dep and
generated dirs (`vendor`, `target`, `Pods`, `migrations`, `coverage`, `venv`, `*.egg-info`) that
grep should still be able to search. So this asserts pair equality plus a shared core, never
that all three are one set.

Run:
    PYTHONPATH=services python -m unittest llm_core.tools.tests.test_deny_set_twins -v
"""

import sys
import unittest
from pathlib import Path

# services/ — tests run with PYTHONPATH=services, which reaches orchestrator.* but not
# devtools.*. The backend copies import cleanly without Django (no module-level settings read).
SERVICES = Path(__file__).resolve().parents[3]
if str(SERVICES / 'backend') not in sys.path:
    sys.path.append(str(SERVICES / 'backend'))

from devtools.prompts import _EXCLUDED_DIRS as BACKEND_PROMPTS  # noqa: E402
from llm_core.prompts import _EXCLUDED_DIRS as ORCH_PROMPTS  # noqa: E402
from llm_core.tools import _EXCLUDED_DIRS as ORCH_TOOLS  # noqa: E402
from llm_core.tools import _EXCLUDED_TOP_LEVEL_DIRS as ORCH_TOP_LEVEL  # noqa: E402

ALL_THREE = (
    ('services/llm_core/tools/__init__.py', ORCH_TOOLS),
    ('services/llm_core/prompts/__init__.py', ORCH_PROMPTS),
    ('services/backend/devtools/prompts/__init__.py', BACKEND_PROMPTS),
)

# Denied in all three. Caches and VCS metadata, plus the framework state dirs the named deny
# set has to enumerate for itself now that `startswith('.')` no longer covers them.
#
# `build` and `dist` are NOT here. The grep copies moved them to a repo-root-only prune
# (FB-33): pruned by bare name at any depth, `packages/build-tools/` and a hand-authored
# `src/dist/` were invisible to chat, which then reported "not found in the codebase" — the
# exact failure this file exists to catch, one directory deeper. The TREE copies still deny
# them at any depth, which is why they can no longer be a shared core.
CORE = (
    '.git',
    'node_modules',
    '__pycache__',
    '.venv',
    '.mypy_cache',
    '.pytest_cache',
    '.tox',
    '.cache',
    '.idea',
    '.gradle',
    '.ruff_cache',
    '.eggs',
    '.agents',
    '.varic-release',
    'worktrees',
    '.claude',
    '.svelte-kit',
    '.nuxt',
    '.turbo',
    '.yarn',
    '.parcel-cache',
    '.angular',
    '.terraform',
    '.serverless',
    '.vercel',
    '.netlify',
    '.nx',
    '.expo',
    '.dart_tool',
    '.pnpm-store',
    '.history',
    '.hg',
    '.svn',
)

# Denied in NONE of the three. Written law the model must be able to read — the exact dirs the
# blanket dot-prune used to hide.
NEVER_DENIED = ('.github', '.husky', '.circleci')


class DenySetTwinsTestCase(unittest.TestCase):
    def test_prompts_twins_agree(self):
        self.assertEqual(
            set(ORCH_PROMPTS),
            set(BACKEND_PROMPTS),
            'services/llm_core/prompts/__init__.py and services/backend/devtools/prompts/__init__.py '
            'declare themselves twins; their _EXCLUDED_DIRS have drifted',
        )

    def test_grep_prunes_build_and_dist_at_the_top_level_only(self):
        self.assertEqual(set(ORCH_TOP_LEVEL), {'build', 'dist'})

    def test_generated_output_names_are_never_pruned_at_depth_by_grep(self):
        # The FB-33 regression: `packages/build-tools/` and `apps/x/dist/` are source in
        # plenty of real repos, and a bare-name prune made them unsearchable.
        for name in ('build', 'dist'):
            with self.subTest(dir=name):
                self.assertNotIn(name, ORCH_TOOLS, f'{name} must be a repo-root-only prune')

    def test_the_tree_copies_still_prune_generated_output_at_depth(self):
        # Unchanged on purpose: the file TREE is a summary shown to the model, and a
        # compiled bundle listed at depth is noise there, not a hidden search result.
        for label, denied in (
            ('services/llm_core/prompts/__init__.py', ORCH_PROMPTS),
            ('services/backend/devtools/prompts/__init__.py', BACKEND_PROMPTS),
        ):
            for name in ('build', 'dist'):
                with self.subTest(copy=label, dir=name):
                    self.assertIn(name, denied)

    def test_core_denials_in_all_three(self):
        for label, denied in ALL_THREE:
            for name in CORE:
                with self.subTest(copy=label, dir=name):
                    self.assertIn(name, denied, f'{name} must stay denied in {label}')

    def test_ci_and_hook_dirs_denied_nowhere(self):
        for label, denied in ALL_THREE:
            for name in NEVER_DENIED:
                with self.subTest(copy=label, dir=name):
                    self.assertNotIn(name, denied, f'{name} must stay visible in {label}')


if __name__ == '__main__':
    unittest.main()
