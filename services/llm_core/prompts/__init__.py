# Vendored from backend/devtools/prompts/__init__.py (M6 R2). Django-optional via _UNSET;
# callers pass project_root=store.repo_path. The desktop bundles orchestrator/ +
# runner/ (NOT backend/), so this is copied in for self-contained local chat.
# Keep in sync with the backend copy.
"""
devtools/prompts/__init__.py

Two responsibilities:
1. build_file_tree()    — walks the project root and returns an indented tree string.
2. assemble_system_prompt() — builds the complete system prompt for the planning chat.

No Django or API dependencies in build_file_tree() — it is unit-testable in isolation.
assemble_system_prompt() reads system-architecture.md from the .claude directory.

WHERE THE CODE IS. This module is now the family's import surface: it re-exports every
name — the definitions AND the imports the original module bound — so no call site had
to change, and the implementation lives in flat siblings.

  - `prompts_policy`   — the deny set, the budgets, the sentinel, the tree cache
  - `prompts_tree`     — build_file_tree: the walk, the git-ref listing, the cap
  - `prompts_arch`     — section 1, `.claude/system-architecture.md` in its three states
  - `prompts_branch`   — section 2a, the paragraph naming WHICH tree is being read
  - `prompts_toolhelp` — section 3, the tool-usage instructions (twinned with cloud)
  - `prompts_assemble` — assemble_system_prompt: the composition itself

The siblings reach back through `prompts_ns.prompts`, never by value, for the reasons
that module's docstring records. `_UNSET` is the one deliberate exception: a
default-argument sentinel whose semantics are identity, imported by value from the
LEAF.
"""

import logging  # noqa: F401  (re-exported: the original module bound it)
import os  # noqa: F401  (re-exported: the original module bound it)
import time  # noqa: F401  (re-exported: the original module bound it)
from pathlib import Path  # noqa: F401  (re-exported: the original module bound it)

from .. import refscope  # noqa: F401  (re-exported: reached as prompts.refscope)
from ..runtime.fileclass import (
    should_show_in_tree,  # noqa: F401  (re-exported: reached via the view)
)
from .arch import (
    _arch_placeholder,  # noqa: F401  (re-export)
    _get_claude_dir,  # noqa: F401  (re-export)
    _read_system_architecture,  # noqa: F401  (re-export)
    _ref_system_architecture,  # noqa: F401  (re-export)
)
from .assemble import assemble_system_prompt  # noqa: F401  (re-export)
from .branch import (
    _BASE_NOTE,  # noqa: F401  (re-export)
    _CHECKOUT_NOTE,  # noqa: F401  (re-export)
    _CHECKOUT_UNNAMED_NOTE,  # noqa: F401  (re-export)
    _REF_NOTE,  # noqa: F401  (re-export)
    _STREAM_TREE_HEADER,  # noqa: F401  (re-export)
    _UNAVAILABLE_NOTE,  # noqa: F401  (re-export)
    branch_note,  # noqa: F401  (re-export)
)
from .policy import (
    _CACHE_TTL,  # noqa: F401  (re-export)
    _EXCLUDED_DIRS,  # noqa: F401  (re-export: read by test_deny_set_twins)
    _MAX_CHARS,  # noqa: F401  (re-export)
    _NO_REPO_TOOL_RESULT,  # noqa: F401  (re-export)
    _NO_REPO_TREE,  # noqa: F401  (re-export)
    _UNSET,  # noqa: F401  (re-export)
    _tree_cache,  # noqa: F401  (re-export: the SAME dict, only ever mutated in place)
    logger,  # noqa: F401  (re-export)
)
from .toolhelp import (  # noqa: F401  (re-exports)
    NO_TOOLS_NOTE,
    _no_tools_instructions,
    _tool_instructions,
)
from .tree import (
    _build_tree_lines,  # noqa: F401  (re-export)
    _cap_and_cache,  # noqa: F401  (re-export)
    _get_project_root,  # noqa: F401  (re-export)
    _ref_file_tree,  # noqa: F401  (re-export)
    _should_include_file,  # noqa: F401  (re-export)
    _tree_lines_from_paths,  # noqa: F401  (re-export)
    build_file_tree,  # noqa: F401  (re-export)
    invalidate_file_tree_cache,  # noqa: F401  (re-export)
)
