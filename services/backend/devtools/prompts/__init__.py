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
  - `prompts_tree`     — build_file_tree: the walk, the per-root cache, the cap
  - `prompts_assemble` — assemble_system_prompt, and section 1 that feeds it

`_tool_instructions` — section 3, the block shipped to the model — did NOT move, and
that is deliberate. `orchestrator.tests.test_chat_knows_the_product` opens THIS FILE BY
PATH and asserts the capability section it returns is present in the text, which is how
the two hand-maintained copies are kept from drifting. A gate that names a file does
not fail when the code moves out from under it; it keeps passing and stops checking. So
the text stays where the reader looks, and the orchestrator twin's own copy (which no
one reads by path) is the one that got its own sibling.

The siblings reach back through `prompts_ns.prompts`, never by value, for the reasons
that module's docstring records. `_UNSET` is the one deliberate exception: a
default-argument sentinel whose semantics are identity, imported by value from the LEAF.
"""

import logging  # noqa: F401  (re-exported: the original module bound it)
import time  # noqa: F401  (re-exported: the original module bound it)
from pathlib import Path  # noqa: F401  (re-exported: the original module bound it)

# Section 3 is SHARED with the local plane: one module, read by both, so the two prompts
# cannot drift and a no-tools turn has one wording (`llm_core/prompts/toolhelp.py`).
from llm_core.prompts.toolhelp import (  # noqa: E402, F401  (re-exports)
    NO_TOOLS_NOTE,
    _no_tools_instructions,
    _tool_instructions,
)

from ..fileclass import should_show_in_tree  # noqa: F401  (re-exported: reached via the view)
from .assemble import (
    _get_claude_dir,  # noqa: F401  (re-exported: reached as prompts._get_claude_dir)
    _read_system_architecture,  # noqa: F401  (re-exported: reached as prompts._read_system_architecture)
    assemble_system_prompt,  # noqa: F401  (re-exported: reached as prompts.assemble_system_prompt)
    assemble_workspace_prompt,  # noqa: F401
)
from .policy import (
    _CACHE_TTL,  # noqa: F401  (re-exported: reached as prompts._CACHE_TTL)
    _EXCLUDED_DIRS,  # noqa: F401  (re-exported: read by test_deny_set_twins)
    _MAX_CHARS,  # noqa: F401  (re-exported: reached as prompts._MAX_CHARS)
    _NO_REPO_TOOL_RESULT,  # noqa: F401  (re-exported: reached as prompts._NO_REPO_TOOL_RESULT)
    _NO_REPO_TREE,  # noqa: F401  (re-exported: read by test_multirepo_chat)
    _UNSET,  # noqa: F401  (re-exported: reached as prompts._UNSET)
    _tree_cache,  # noqa: F401  (re-exported: the SAME dict, only ever mutated in place)
    logger,  # noqa: F401  (re-exported: reached as prompts.logger)
)
from .tree import (
    _build_tree_lines,  # noqa: F401  (re-exported: reached as prompts._build_tree_lines)
    _get_project_root,  # noqa: F401  (re-exported: reached as prompts._get_project_root)
    _should_include_file,  # noqa: F401  (re-exported: reached as prompts._should_include_file)
    build_file_tree,  # noqa: F401  (re-exported: reached as prompts.build_file_tree)
    invalidate_file_tree_cache,  # noqa: F401  (re-exported: reached by four suites)
)
