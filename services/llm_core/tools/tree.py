"""`list_files` — seeing what is in the repository instead of guessing at it.

WHY THIS EXISTS. `read_file` was the only tool in the workflow catalog, and there is no
checkout on the cloud plane, so a step answering a question about an unfamiliar repo had
to invent exact repo-relative paths and spend its call budget finding out they were
wrong. Measured on `varic-org/checkout-sim`: the model guessed the DIRECTORIES right
(`services/`, `packages/`) and every FILENAME wrong, burned the budget on 404s, and fell
back to paraphrasing README.md while reporting that "all service source paths returned
404". The code was sixteen files away. That is the failure `docs/BUILDING_SMART_FEATURES`
R4 names — a handout, or in this case no retrieval at all, in place of a tool — and
`docs/WHY_THEY_WORK` §1.2: Anthropic threw RAG out of Claude Code because agentic search
beat it, and agentic search starts with being able to SEE the tree.

`render_listing` IS THE SHARED HALF and both planes call it. The two planes' bodies must
differ — the desktop walks a checkout, the cloud reads GitHub's git/trees API — but the
TEXT the model reads must not, or the same graph teaches the model two different things
about how to drill down. It lives in `llm_core` (the one model layer, shared by all three
planes) rather than being twinned like the older file tools: a brand-new function with no
twin gains nothing from a second copy and a pin.

BOUNDING IS THE WHOLE DESIGN. A listing that floods the prompt is a different failure, not
a fix — more context does not mean better answers. So the output is folded to the deepest
folder level that FITS `TREE_MAX_ROWS`, a folded row says how many files it hides, and
every bound is stated in the header. The model's next move is always the same: pass a
folded row back as `path`.

Re-exported from `tools`; reaches back through `tools_ns.tools`.
"""

import os
from pathlib import Path

from .limits import _UNSET
from .ns import tools

#: Most rows one listing may print. ~300 short paths is a few thousand tokens — one
#: call's worth of budget, against the several failed `read_file` guesses it replaces.
#: Past it the listing FOLDS (see `_fold`) rather than truncating, because half a tree
#: in alphabetical order is a worse answer than a complete map at lower resolution.
TREE_MAX_ROWS = 300

#: Deepest folder level a listing will ever print, before folding for size. Beyond this
#: the model should be naming a folder, not reading a wall of paths.
TREE_MAX_DEPTH = 8

#: Hard ceiling on files COLLECTED by the local walk. A repo past this is listed
#: incompletely and SAYS so; it is not silently sampled.
TREE_MAX_FILES = 20_000

#: What the model is told this tool is for. The first sentence is the one that changes
#: behaviour: the failure was a model that never considered listing before reading.
LIST_FILES_DESCRIPTION = (
    'List what is actually in the project repository. Call this BEFORE read_file '
    'whenever you do not already know the exact path — a guessed path costs a tool call '
    'and tells you nothing. Omit `path` for the top of the repository, or pass a folder '
    'to list inside it. A row ending in / is a folder: pass it back as `path` to open it.'
)


def _fold(rels, depth):
    """`[(row, files_hidden_or_None)]` — every path at most `depth` segments deep.

    A path deeper than `depth` collapses into its ancestor folder row (which ends in
    `/`), and the folder carries the COUNT of what it hides. The count is the part that
    matters: a bare folder name tells the model there is something there, the count tells
    it whether opening it is worth one of its remaining calls.
    """
    counts, order = {}, []
    for rel in rels:
        parts = rel.split('/')
        if len(parts) <= depth:
            key, hidden = rel, None
        else:
            key, hidden = '/'.join(parts[:depth]) + '/', 1
        if key not in counts:
            counts[key] = hidden
            order.append(key)
        elif hidden is not None:
            counts[key] = (counts[key] or 0) + 1
    return [(k, counts[k]) for k in order]


def render_listing(rel_paths, prefix='', incomplete='', hidden=0):
    """The listing text BOTH planes return.

    `rel_paths` are relative to the folder being listed and are already safe to print
    (each plane defangs them with its own path sanitiser — there is one defanging rule
    per plane and this must not become a second). `prefix` is that folder, so every row
    prints as a REPO-RELATIVE path the model can paste straight into `read_file` or back
    into `path`; a row relative to the current folder is one more thing to get wrong.

    `incomplete` is a sentence naming a KNOWN GAP in the listing — GitHub truncating a
    huge tree, a walk hitting its file ceiling. It is printed FIRST, because a bound the
    model reads after the data is a bound it has already reasoned past.

    `hidden` is how many entries the binary/noise filter dropped. Disclosed for the same
    reason `grep_code` discloses its skips: a known gap that is concealed teaches the
    model to trust a listing more than it should.
    """
    rels = sorted(set(rel_paths))
    where = prefix.rstrip('/') or 'the repository root'
    if not rels:
        head = f'{where} — no files.'
        return '\n'.join(x for x in (incomplete, head) if x)

    depth = TREE_MAX_DEPTH
    rows = _fold(rels, depth)
    while len(rows) > TREE_MAX_ROWS and depth > 1:
        depth -= 1
        rows = _fold(rels, depth)

    notes = [f'{where} — {len(rels):,} file(s).']
    if any(n is not None for _, n in rows):
        notes.append(
            f'Folded to {depth} level(s): a row ending in / is a folder and the count is '
            'what it holds — pass that folder back as `path` to list inside it.'
        )
    if len(rows) > TREE_MAX_ROWS:
        notes.append(
            f'Only the first {TREE_MAX_ROWS:,} of {len(rows):,} rows are printed; the '
            'rest are not listed here. Narrow with `path`.'
        )
        rows = rows[:TREE_MAX_ROWS]
    if hidden:
        notes.append(f'{hidden:,} binary/noise file(s) are not listed.')

    body = [f'{prefix}{row}' + (f'  ({n:,} file(s))' if n is not None else '') for row, n in rows]
    return '\n'.join([*([incomplete] if incomplete else []), *notes, '', *body])


def list_files(path=None, project_root=_UNSET) -> str:
    """`list_files` on a real checkout — the desktop plane's body.

    Returns a plain string in every case, error included: the caller is a model, not a
    stack trace. Every refusal comes from `_resolve_search_scope`, which already words a
    bad `path` as a fact about THAT path and never about the repository — the distinction
    `read_file`'s docstring records a model getting wrong and giving up on.
    """
    if project_root is None:
        return tools._NO_REPO_RESULT
    root = tools._get_project_root() if project_root is tools._UNSET else Path(project_root)
    search_root, label, error = tools._resolve_search_scope(
        root, path, absent_hint=tools._ABSENT_HINT_LIST
    )
    if error:
        return error
    rels, hidden, over, unreadable = _collect(search_root)
    notes = []
    if over:
        notes.append(
            f'INCOMPLETE: this folder holds more than {TREE_MAX_FILES:,} files and the '
            'walk stopped there. What follows is a part of it, not all of it — pass a '
            'subfolder as `path` to list that folder completely.'
        )
    if unreadable:
        notes.append(f'{unreadable:,} folder(s) could not be read and are not listed.')
    prefix = '' if label == '.' else label.rstrip('/') + '/'
    return render_listing(
        [tools._safe_rel(r) for r in rels], prefix, incomplete=' '.join(notes), hidden=hidden
    )


def _collect(search_root):
    """`(rel_paths, hidden, over_ceiling, unreadable_dirs)` under `search_root`.

    The prune rules are `grep_code`'s, deliberately: a listing that advertises files the
    search cannot see, or hides files it can, is two tools disagreeing about what the
    repository is. `build/` and `dist/` are pruned only at the TOP of the walk for the
    reason `_EXCLUDED_TOP_LEVEL_DIRS` records — at depth they are as likely to be source
    as output.
    """
    rels, hidden, unreadable = [], 0, 0
    over = False
    top = os.path.normpath(str(search_root))

    def _walk_error(_exc):
        nonlocal unreadable
        unreadable += 1

    for dirpath, dirnames, filenames in os.walk(search_root, onerror=_walk_error):
        denied = tools._EXCLUDED_DIRS
        if os.path.normpath(dirpath) == top:
            denied = tools._EXCLUDED_DIRS | tools._EXCLUDED_TOP_LEVEL_DIRS
        dirnames[:] = sorted(d for d in dirnames if d not in denied and not tools.is_dotgit(d))
        for filename in sorted(filenames):
            # A worktree's or submodule's `.git` is a FILE naming a folder elsewhere on disk.
            if tools.is_dotgit(filename):
                continue
            if not tools.should_show_in_tree(filename):
                hidden += 1
                continue
            if len(rels) >= TREE_MAX_FILES:
                over = True
                return rels, hidden, over, unreadable
            rels.append(os.path.relpath(os.path.join(dirpath, filename), top))
    return rels, hidden, over, unreadable
