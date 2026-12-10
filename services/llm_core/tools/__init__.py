# Vendored from backend/devtools/tools/__init__.py (M6 R2), now the ONLY copy: desktop chat
# runs it locally and the box's executor runs it for cloud chat (the backend copy went with
# the backend clone, PR14). Callers pass project_root.
"""
llm_core/tools/__init__.py

Pure Python utilities for codebase-awareness tooling: read_file and grep_code.
No Django or API dependencies — fully unit-testable in isolation.

Project root is resolved from Django's BASE_DIR when available, but callers
may supply an explicit root for testing.

WHERE THE CODE IS. This module is now the family's import surface: it re-exports
every name — the definitions AND the imports the original module bound — so no call
site had to change, and the implementation lives in flat siblings.

  - `tools_limits`  — the deny sets, the byte/time budgets, the sentinels, the root
  - `tools_safety`  — making untrusted text (pattern, match line, path) safe to print
  - `tools_read`    — `read_file` and its git-ref twin
  - `tools_scope`   — the extension filter and the `path` scope
  - `tools_facts`   — what a search ACTUALLY did, and the R135 sentences that say so
  - `tools_rg`      — the ripgrep engine (argv, --json stream)
  - `tools_walk`    — the bounded os.walk engine, the guaranteed one
  - `tools_grep`    — `grep_code` and the `git grep` branch engine
  - `tools_edit`    — `edit_file`

The siblings reach back through `tools_ns.tools`, never by value: the tests patch
names HERE (`orch_tools.time`, `orch_tools.should_show_in_tree`,
`orch_tools.threading.Timer`), and a frozen import would leave the patch unseen and
the test pinning nothing. `tools_ns`'s docstring names the two deliberate exceptions.

The ONE thing that did not move is the ripgrep probe cache at the bottom. `_rg_probe`
is mutable module state rebound through `global`, and both planes' rg suites pin it by
ASSIGNING to the module attribute (`module._rg_probe = (fake_rg, None)`) — a copy
re-exported from a sibling would have swallowed that write while `_rg_spec` kept
reading the original. State a test writes to has to live on the module the test names.
"""

import base64  # noqa: F401  (re-exported: the original module bound it)
import contextlib  # noqa: F401  (re-exported: the original module bound it)
import json  # noqa: F401  (re-exported: the original module bound it)
import logging  # noqa: F401  (re-exported: the original module bound it)
import os  # noqa: F401  (re-exported: the original module bound it)
import re  # noqa: F401  (re-exported: the original module bound it)
import shutil
import subprocess

# `threading` and `time` are NOT decoration: the timeout harness rebinds
# `orch_tools.time` and mutates `orch_tools.threading.Timer`, and the siblings read
# both back through `tools_ns.tools` — so the name has to live HERE to be patchable.
import threading  # noqa: F401  (re-exported: patched by the timeout tests)
import time  # noqa: F401  (re-exported: patched by the timeout tests)
from pathlib import Path  # noqa: F401  (re-exported: the original module bound it)

from .. import refscope  # noqa: F401  (re-exported: the original module bound it)

# `should_show_in_tree` is rebound by the timeout harness, same as `time` above.
from ..runtime.fileclass import (  # noqa: F401
    looks_like_text,  # noqa: F401  (re-exported: reached as tools.looks_like_text)
    should_show_in_tree,  # noqa: F401  (re-exported: patched by the timeout tests)
)
from .edit import (
    _EDIT_MAX_BYTES,  # noqa: F401  (re-exported: reached as tools._EDIT_MAX_BYTES)
    edit_file,  # noqa: F401  (re-exported: reached as tools.edit_file)
)
from .facts import (
    _WALK_NARROWING,  # noqa: F401  (re-exported: reached as tools._WALK_NARROWING)
    _budget_reason,  # noqa: F401  (re-exported: reached as tools._budget_reason)
    _grep_report,  # noqa: F401  (re-exported: reached as tools._grep_report)
    _scope_phrase,  # noqa: F401  (re-exported: reached as tools._scope_phrase)
    _search_facts,  # noqa: F401  (re-exported: reached as tools._search_facts)
)
from .grep import (
    _ref_grep,  # noqa: F401  (re-exported: reached as tools._ref_grep)
    grep_code,  # noqa: F401  (re-exported: reached as tools.grep_code)
)
from .limits import (
    _BINARY_SNIFF_BYTES,  # noqa: F401  (re-exported: reached as tools._BINARY_SNIFF_BYTES)
    _EXCLUDED_DIRS,  # noqa: F401  (re-exported: reached as tools._EXCLUDED_DIRS)
    _EXCLUDED_TOP_LEVEL_DIRS,  # noqa: F401  (re-exported: reached as tools._EXCLUDED_TOP_LEVEL_DIRS)
    _GREP_MAX_FILE_BYTES,  # noqa: F401  (re-exported: reached as tools._GREP_MAX_FILE_BYTES)
    _GREP_MAX_RESULTS,  # noqa: F401  (re-exported: reached as tools._GREP_MAX_RESULTS)
    _GREP_TIMEOUT_CEILING_SECONDS,  # noqa: F401  (re-exported: reached as tools._GREP_TIMEOUT_CEILING_SECONDS)
    _GREP_TIMEOUT_SECONDS,  # noqa: F401  (re-exported: reached as tools._GREP_TIMEOUT_SECONDS)
    _MAX_FILE_BYTES,  # noqa: F401  (re-exported: reached as tools._MAX_FILE_BYTES)
    _NO_REPO_RESULT,  # noqa: F401  (re-exported: reached as tools._NO_REPO_RESULT)
    _RG_MAX_LINE_CHARS,  # noqa: F401  (re-exported: reached as tools._RG_MAX_LINE_CHARS)
    _UNSET,  # noqa: F401  (re-exported: reached as tools._UNSET)
    _env_seconds,  # noqa: F401  (re-exported: reached as tools._env_seconds)
    _get_project_root,  # noqa: F401  (re-exported: reached as tools._get_project_root)
    _log,  # noqa: F401  (re-exported: reached as tools._log)
)
from .read import (
    _read_resolved,  # noqa: F401  (re-exported: reached as tools._read_resolved)
    _ref_read,  # noqa: F401  (re-exported: reached as tools._ref_read)
    read_file,  # noqa: F401  (re-exported: reached as tools.read_file)
    read_file_outcome,  # noqa: F401  (re-exported: reached as tools.read_file_outcome)
)
from .rg import (
    _engine_spec,  # noqa: F401  (re-exported: reached as tools._engine_spec)
    _rg_argv,  # noqa: F401  (re-exported: reached as tools._rg_argv)
    _rg_collect,  # noqa: F401  (re-exported: reached as tools._rg_collect)
    _rg_text,  # noqa: F401  (re-exported: reached as tools._rg_text)
)
from .safety import (
    _ECHO_CHARS,  # noqa: F401  (re-exported: reached as tools._ECHO_CHARS)
    _MARKER_LOOKALIKE,  # noqa: F401  (re-exported: reached as tools._MARKER_LOOKALIKE)
    _clip_line,  # noqa: F401  (re-exported: reached as tools._clip_line)
    _defang_markers,  # noqa: F401  (re-exported: reached as tools._defang_markers)
    _safe_echo,  # noqa: F401  (re-exported: reached as tools._safe_echo)
    _safe_rel,  # noqa: F401  (re-exported: reached as tools._safe_rel)
    is_dotgit,  # noqa: F401  (re-exported: reached as tools.is_dotgit)
)
from .scope import (
    _ABSENT_HINT_LIST,  # noqa: F401  (re-exported: reached as tools._ABSENT_HINT_LIST)
    _ABSENT_HINT_SEARCH,  # noqa: F401  (re-exported: reached as tools._ABSENT_HINT_SEARCH)
    _ANY_EXTENSION,  # noqa: F401  (re-exported: reached as tools._ANY_EXTENSION)
    _EXT_SHAPE,  # noqa: F401  (re-exported: reached as tools._EXT_SHAPE)
    ALIASES,  # noqa: F401  (re-exported: reached as tools.ALIASES)
    _matches_extension,  # noqa: F401  (re-exported: reached as tools._matches_extension)
    _normalise_extensions,  # noqa: F401  (re-exported: reached as tools._normalise_extensions)
    _resolve_search_scope,  # noqa: F401  (re-exported: reached as tools._resolve_search_scope)
    unalias,  # noqa: F401  (re-exported: reached as tools.unalias)
)
from .tree import (
    LIST_FILES_DESCRIPTION,  # noqa: F401  (re-exported: reached as tools.LIST_FILES_DESCRIPTION)
    TREE_MAX_DEPTH,  # noqa: F401  (re-exported: reached as tools.TREE_MAX_DEPTH)
    TREE_MAX_FILES,  # noqa: F401  (re-exported: reached as tools.TREE_MAX_FILES)
    TREE_MAX_ROWS,  # noqa: F401  (re-exported: reached as tools.TREE_MAX_ROWS)
    _collect,  # noqa: F401  (re-exported: reached as tools._collect)
    _fold,  # noqa: F401  (re-exported: reached as tools._fold)
    list_files,  # noqa: F401  (re-exported: reached as tools.list_files)
    render_listing,  # noqa: F401  (re-exported: reached as tools.render_listing)
)
from .walk import (
    _python_collect,  # noqa: F401  (re-exported: reached as tools._python_collect)
)

# ---------------------------------------------------------------------------
# Search engines — and the probe cache, the one thing the split could not move
# ---------------------------------------------------------------------------
# The collection step behind grep_code is an ENGINE with one contract: produce
# (results, timed_out, files_scanned, skipped_unreadable[, skipped_outside,
# clipped_files]) for the report assembly, which never changes per engine. Two
# engines exist (FB-34 — a 10s budget spent walking in pure Python is a turn the
# model then spends running out of tool calls):
#   * ripgrep — a real `rg` on PATH, else the Claude Code CLI spawned with
#     argv[0]='rg' (the bundled binary embeds ripgrep 14.1.1 and answers as it),
#     which makes the packaged desktop rg-capable with no new dependency;
#   * the bounded Python walk — the cloud image (which ships neither binary),
#     any pattern whose dialect rg rejects (exit 2: lookaround, \Z, {,5} — all
#     hard errors on 14.1.1, never silent drift), and any rg failure at all.
# VARIC_GREP_ENGINE=python|rg|auto pins the choice (default auto; any other
# value behaves as auto — an unreadable knob may not narrow what gets searched).

_RG_PROBE_TIMEOUT_S = 5
#: Probe cache: None = not yet probed, () = probed and absent, else the
#: (argv0, executable) pair for subprocess. Module-level so the probe's spawns
#: run once per process; tests reset it via _reset_rg_probe or assign directly.
_rg_probe = None


def _reset_rg_probe():
    global _rg_probe
    _rg_probe = None


def _rg_spec():
    """A working ripgrep as (argv0, executable-for-Popen), or None.

    The probe insists on seeing 'ripgrep' back from --version — a claude that
    answers as itself, or any other impostor on PATH, is not a search engine.
    stdin=DEVNULL even here: the same heuristic that redirects a SEARCH to stdin
    (see _rg_collect) must never make the probe hang on an inherited pipe.
    """
    global _rg_probe
    if _rg_probe is not None:
        return _rg_probe or None
    found = None
    candidates = []
    real = shutil.which('rg')
    if real:
        candidates.append((real, None))
    claude = shutil.which('claude')
    if claude:
        candidates.append(('rg', claude))
    for argv0, exe in candidates:
        try:
            probe = subprocess.run(
                [argv0, '--version'],
                executable=exe,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=_RG_PROBE_TIMEOUT_S,
            )
        except Exception:  # noqa: BLE001 — a broken candidate means "next", never a raise
            continue
        if probe.returncode == 0 and probe.stdout.startswith('ripgrep'):
            found = (argv0, exe)
            break
    _rg_probe = found or ()
    return found
