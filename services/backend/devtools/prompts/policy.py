"""What the file tree may show, what it costs, and where it is cached.

The family LEAF: it imports nothing from its siblings, so the things all of them
need — the deny set, the two budgets, the sentinel, the cache and the no-repo
strings — cannot form a cycle.

`logger` is named EXPLICITLY rather than from `__name__`: it is the twin of the
orchestrator copy's, its name is part of what a caller filtering logs sees, and a
sibling's own logger is not a child of the parent's.

`_tree_cache` lives here rather than in `prompts.py` because it is only ever
MUTATED (`[key] =`, `.clear()`), never rebound: the parent re-exports the same dict
object, so `test_multirepo_chat`'s `prompts._tree_cache` assertions and a writer
reaching it through the view are looking at one cache, not two. A name a test
REBOUND by assignment could not be moved this way.

The measured comments travel with the sets they explain — `test_deny_set_twins`
asserts this exact frozenset against `services/llm_core/prompts/__init__.py`'s copy, and a
reader arriving from that failure needs the numbers here.

Re-exported from `prompts`; siblings reach it back through `prompts_ns.prompts`.
"""

import logging

logger = logging.getLogger('varic.devtools.prompts')

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Directories to prune when walking the tree. Includes vendored-dep / build
# output dirs for non-JS/Python stacks (Go, Rust, Java/Maven, iOS) so the tree
# is not flooded now that all source languages are shown.
#
# Dot-directories are denied BY NAME, never by the leading dot. The blanket
# `startswith('.')` prune this replaces left .github/ out of every tree — so a
# tree handed to a model as "the project" silently omitted the CI config, the
# same class of lie as the invisible-.jsx whitelist above. CI/hook dirs
# (.github, .husky, .circleci) are written law and must be visible.
_EXCLUDED_DIRS = frozenset(
    {
        'node_modules',
        '.git',
        '__pycache__',
        '.next',
        'build',
        '.venv',
        'venv',
        'dist',
        '.mypy_cache',
        '.pytest_cache',
        'migrations',
        'coverage',
        '.tox',
        '.eggs',
        '*.egg-info',
        '.cache',
        '.idea',
        '.gradle',
        '.ruff_cache',
        'vendor',
        'target',
        'Pods',
        # Generated output, same class as dist/build: .agents/ and .varic-release/
        # are written by tooling (both gitignored).
        # Dot-dirs sort to the FRONT of the tree, so generated files left in would
        # eat the ~8000-char budget before the walk ever reaches real source.
        '.agents',
        '.varic-release',
        # git-worktree scratch. .claude/worktrees/ holds full checkouts of the repo
        # itself (1.4 GB / 45k files measured on this one) — same budget problem,
        # several orders of magnitude worse.
        'worktrees',
        # Framework/tool caches a NAMED deny set has to enumerate for itself — the
        # blanket `startswith('.')` prune got every one of these for free. Omitting
        # them is not cosmetic: dot-dirs sort to the FRONT of the walk, so on a
        # mainstream repo shape they spend the whole budget before it reaches src/.
        # MEASURED on a 12,021-file fixture (src/ + .github/ + .yarn/ + .svelte-kit/
        # + .terraform/, smaller than a real Yarn-Berry zero-install checkout) with
        # these missing: the tree truncated at 8069 chars having listed .github/ and
        # .svelte-kit/ and NOT ONE line of application source.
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
        # The other VCS metadata dirs, denied for the same reason as .git.
        '.hg',
        '.svn',
        # Agent-tooling config, not the customer's source — and the parent of the
        # worktrees entry above. MEASURED on this repo: 71 lines / 1984 chars =
        # 24.6% of the ~8000-char budget, displacing 48 lines of real app source
        # (ChatTab.tsx, HarnessSection.tsx, all of Room/ and ProjectsPage/). Any
        # customer whose team uses Claude Code has one.
        '.claude',
    }
)

# Which FILES appear in the tree is decided by fileclass.should_show_in_tree
# (a binary/media denylist), NOT an extension whitelist — a whitelist silently
# hid every non-enumerated language (this is the .jsx-invisible bug's root).

# Approximate token budget.  A token is roughly 4 characters; 2000 tokens ≈ 8000 chars.
_MAX_CHARS = 8_000

# Cache TTL in seconds (1 hour).
_CACHE_TTL = 3_600

# Sentinel distinguishing "caller passed no root" (legacy/test/non-project →
# resolve to BASE_DIR) from "caller passed root=None" (real project whose repo
# is unavailable → emit the unavailable result, never BASE_DIR).
_UNSET = object()

# ---------------------------------------------------------------------------
# Module-level cache (timestamp + value).
# This is intentionally simple — no Django cache framework needed.
# ---------------------------------------------------------------------------

# Keyed by resolved root path → (expires_at, tree). Keying on the root prevents
# project A's tree being served to project B (cross-project leak).
_tree_cache: dict[str, tuple[float, str]] = {}

# Result returned by the file tools / tree builder when a project has no
# connected repository available. Never falls back to varic contents.
_NO_REPO_TREE = '[no connected repository: file tree is unavailable for this project]'
_NO_REPO_TOOL_RESULT = (
    'This project has no connected repository available; file tools are disabled.'
)

# The turn's rule when the project's box has no channel (`box_code.OfflineCodeReader`). The
# opening and closing sentences are the product's own words (the chat offline mock), so the
# answer reads the same whichever model gives it. `{ticket}` is filled only for a
# workstream's chat: General chat creates nothing, so it never offers a ticket.
_BOX_OFFLINE_RULE = """
## The worker is offline this turn

{box} -- the worker that holds this project's code -- is not connected, so read_file and
grep_code return "[unavailable] Worker offline" and the file tree above is empty. Knowledge,
connected sources, databases and uploaded files still work.

- Make NO claim about code you have not read this turn: not what a file contains, not
  whether something exists, not how it is implemented. Earlier answers in this conversation
  may be stale; do not restate them as current.
- Open the answer with exactly: "{box} is offline, so I couldn’t read the code for this."
- Then answer whatever the other sources can, naming the source each fact came from.
- Close with: "Ask again once the worker is back and I’ll check the implementation."{ticket}
"""

# The same rule for a project with no box at all (`box_code.NoBoxCodeReader`): the repo lives
# only on a box, so there is no code to read, and nothing is "back" to wait for.
_NO_BOX_RULE = """
## No worker holds this project's code

No worker is connected to this project, and the code lives only on its worker, so read_file and
grep_code return "[unavailable] No worker is connected" and the file tree above is empty.
Knowledge, connected sources, databases and uploaded files still work.

- Make NO claim about code you have not read this turn: not what a file contains, not
  whether something exists, not how it is implemented. Earlier answers in this conversation
  may be stale; do not restate them as current.
- Open the answer with exactly: "No worker is connected to this project, so I couldn’t read the code for this."
- Then answer whatever the other sources can, naming the source each fact came from.
- Close with: "Connect a worker on the Your worker tab and I’ll check the implementation."
"""

_BOX_OFFLINE_TICKET = (
    ' Then offer: "Or queue this as a ticket — use the Extract tickets button beside Send; '
    'it runs when the worker is back."'
)
