"""What the file tools are bounded BY, and the root they are bounded TO.

The deny sets, the byte and time budgets, the env knob that reads one, the two
sentinels, and `_get_project_root`. Everything here is read by three or more
siblings, so it is the family's LEAF: it imports nothing else from the family and
therefore cannot be half of a cycle.

The measured comments on `_EXCLUDED_DIRS` and `_EXCLUDED_TOP_LEVEL_DIRS` travel with
the sets, not with the walk that applies them — `test_deny_set_twins` asserts these
exact frozensets, and a reader arriving from that failure needs the numbers here.

Re-exported from `tools`; siblings reach it back through `tools_ns.tools`.
"""

import logging
import os
from pathlib import Path

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MAX_FILE_BYTES = 50 * 1024  # 50 KB

# Directories pruned from the walk. Dot-directories are denied BY NAME, never by
# the leading dot. The blanket `startswith('.')` prune this replaces made
# .github/, .husky/ and .circleci/ invisible, so grep_code answered
# "[no matches] … not found in the codebase" for CI config that was right there
# — measured: 'ubuntu-latest' against a repo whose .github/workflows/ci.yml
# contains it twice. That is the failure _normalise_extensions' docstring names:
# a search tool may return no matches; it may not be confidently wrong.
# '.git' MUST stay here or every search greps pack files.
_EXCLUDED_DIRS = frozenset(
    {
        'node_modules',
        '.git',
        '__pycache__',
        '.next',
        '.venv',
        '.mypy_cache',
        '.pytest_cache',
        '.tox',
        '.cache',
        '.idea',
        '.gradle',
        '.ruff_cache',
        '.eggs',
        # Generated output, same class as dist/build: .agents/ is written by
        # export_agents, .varic-release/ by the release script (both gitignored).
        '.agents',
        '.varic-release',
        # git-worktree scratch. .claude/worktrees/ holds full checkouts of the repo
        # itself (1.4 GB / 45k files measured on this one), so walking it re-walks
        # the whole repo once per worktree. MEASURED: with 'worktrees' removed from
        # this set, a search of that checkout returns "[timeout] Search exceeded 2s
        # time limit. No results collected" — the same lie in a different wrapper.
        'worktrees',
        # Framework/tool caches a NAMED deny set has to enumerate for itself — the
        # blanket `startswith('.')` prune got every one of these for free. Each is a
        # dep/build cache measured in thousands of small files, and the budget they
        # eat here is the 2s one: on a 12,021-file fixture (src/ + .github/ + .yarn/
        # + .svelte-kit/ + .terraform/, smaller than a real Yarn-Berry zero-install
        # checkout) a search that costs 0.00s with these denied costs 0.43s without.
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
        # worktrees entry above. That entry already prunes the expensive part, but
        # searching this repo through it still measured 1.51s against a 2s budget;
        # denying the parent outright buys the margin back.
        '.claude',
    }
)

# Denied ONLY at the top level of the repo, never by bare name at depth. `build/`
# and `dist/` next to package.json are generated output; `packages/build-tools/`,
# `src/dist/` and a hand-authored `dist/` inside a subproject are SOURCE, and the
# any-depth prune made them invisible to chat — which then answered "not found in
# the codebase" (FB-33, the same failure class as FB-1). A repo-root prune keeps
# the cheap win (a compiled bundle tree is the expensive thing to walk) without
# claiming a name is generated output wherever it appears.
#
# IT IS NOT FREE, and the numbers are here so the next person does not have to
# re-measure. Unfiltered search of THIS repo, FILES OPENED (deterministic, measured
# twice by two people): 2,968 with the old any-depth prune, 11,361 without it —
# essentially all of the difference being the 3.0 GB packaged Electron app at
# apps/desktop/dist. Wall clock is NOT deterministic and three runs disagreed
# (0.7→3.0s, 0.7→3.6s, 1.5→2.6s depending on page cache); read the file counts, treat
# the timing as "roughly 3-4x". That is affordable against the raised budget below,
# and a repo where it is not now says [timeout]/INCOMPLETE instead of claiming the
# text does not exist. If it ever stops being affordable, the next refinement is a
# manifest-sibling test (a build/ or dist/ next to a package.json / pyproject.toml IS
# output) rather than going back to a bare-name prune.
_EXCLUDED_TOP_LEVEL_DIRS = frozenset({'build', 'dist'})

# Text-vs-binary is decided by fileclass.looks_like_text (denylist + content
# sniff), NOT an extension whitelist — a whitelist rejected every non-enumerated
# language (Java, Ruby, Go, …), the same root cause as the invisible-.jsx tree.


def _env_seconds(name: str, default: int, floor: int, ceiling: int) -> int:
    """A seconds knob from the env: garbage falls back to the default, out-of-range
    clamps to the nearest bound, one WARNING either way. Same hardening as agent_sdk's
    copy — inlined because tools.py must import cleanly with no orchestrator/Django
    deps (the box's executor runs it too, with neither installed).

    The CEILING is not decoration. `int()` accepts '10_000' and '999999999' happily,
    and a knob that can be set to eleven years is a knob that can turn a chat turn
    into a hang — the exact failure the budget exists to bound.
    """
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        val = int(raw)
    except ValueError:
        _log.warning('%s=%r is not an integer — using %ds', name, raw, default)
        return default
    if val < floor:
        _log.warning('%s=%r is below the %ds floor — using %ds', name, raw, floor, floor)
        return floor
    if val > ceiling:
        _log.warning('%s=%r is above the %ds ceiling — using %ds', name, raw, ceiling, ceiling)
        return ceiling
    return val


# MEASURED (FB-33): searching THIS repo for a single phrase unfiltered used 1.5-2.5s of
# a 2.00s budget with every deny below already applied. On a customer repo the unfiltered
# attempt simply timed out, and the model could not tell a timeout from an absence. The
# fix is `path` scoping (a scoped search is orders of magnitude cheaper) plus a budget
# that can actually finish an unscoped one. Still bounded, and now with a ceiling — a
# chat turn may not hang on a walk.
_GREP_TIMEOUT_CEILING_SECONDS = 120

_GREP_TIMEOUT_SECONDS = _env_seconds('VARIC_GREP_TIMEOUT_S', 10, 1, _GREP_TIMEOUT_CEILING_SECONDS)

_GREP_MAX_RESULTS = 50

# Per-file read cap for the SEARCH. read_file has had one (50 KB) since forever; the
# search had none, so a 600 MB single-line generated bundle was decoded whole into
# memory (+338 MB RSS measured) inside a turn the user is waiting on. A match past
# 2 MiB in one file is not worth that, and the clip is disclosed, never silent.
_GREP_MAX_FILE_BYTES = 2 * 1024 * 1024

#: Bytes of the head sampled for the NUL-byte binary sniff — fileclass's _SNIFF_BYTES,
#: applied to the bytes grep has already read rather than to a second open().
_BINARY_SNIFF_BYTES = 8192

#: Longest match line the ripgrep engine returns, in characters. The Python walk's
#: 2 MiB per-file clip bounded line length as a side effect; rg streams whole files
#: (no --max-filesize — see _rg_argv) and `--max-columns` is a NO-OP under --json
#: (measured on 14.1.1), so the cap is applied here, to the OUTPUT line. The clip
#: note uses parentheses so it can never impersonate one of this module's markers.
_RG_MAX_LINE_CHARS = 500

# Result returned when a real project has no connected repository available.
# Never falls back to varic (BASE_DIR) contents for a real project.
_NO_REPO_RESULT = 'This project has no connected repository available; file tools are disabled.'

# Sentinel distinguishing "caller passed no root" (legacy/test/non-project →
# resolve to BASE_DIR) from "caller passed root=None" (real project whose repo
# is unavailable → emit the unavailable result, never BASE_DIR).
_UNSET = object()

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


# Markers that identify the repo root in BOTH layouts we run in — the host checkout and
# the /app volume mount. `.claude` is the one that survived the 2026-06-24 monorepo
# regroup; `.git` is the backstop for a checkout without one.
#
# WHY MARKERS AND NOT A LEVEL COUNT. This function used to look for `manage.py` or
# `frontend/` within four levels, and post-regroup NEITHER exists at any of them
# (`frontend` became `apps/frontend`, `manage.py` lives under `services/backend`). Every
# lookup fell to the last-resort line and returned `services/orchestrator`, so a file tool
# called without an explicit root read, searched and CONTAINED itself inside the
# orchestrator package instead of the repo. The two layouts genuinely differ in depth, so a
# count cannot be right for both; the marker can. Same reasoning as
# `prompts_tree._get_project_root`, which searches for `.claude` for exactly this reason.
_ROOT_MARKERS = ('.claude', '.git')


def _get_project_root() -> Path:
    """The repo root, for the file tools' LEGACY fallback only.

    Every production caller passes an explicit `project_root`; this is what
    `tools_read`/`tools_grep`/`tools_edit` fall back to when the sentinel `_UNSET` arrives
    (prompts_assemble records the same). Django's BASE_DIR still wins where there is a
    Django (the backend twin of this module); the orchestrator has none, so the search
    below is the live path here.
    """
    try:
        from django.conf import settings

        return Path(settings.BASE_DIR).resolve()
    except Exception:  # noqa: BLE001 — no Django is the normal case in the orchestrator
        here = Path(__file__).resolve()
        for candidate in here.parents:
            if any((candidate / marker).exists() for marker in _ROOT_MARKERS):
                return candidate
        # Last resort: the package that holds this file.
        return here.parent.parent
