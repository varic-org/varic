"""`grep_code` — the surface, the engine choice, and the git-ref engine.

`grep_code` validates, scopes, picks an engine (ripgrep, else the bounded walk),
and hands the collection facts to `_grep_report`. `_ref_grep` is the third engine:
`git grep` against a stream's branch with no checkout, so a stream's chat searches
the code that stream actually wrote. It NEVER falls back to the working tree — a
silent fall-back would put the model back on `main` while the prompt tells it it is
reading `runner/stream-19`, which is the original bug with a sentence vouching for it.

NO EXCEPTION EVER ESCAPES either function: every failure is a returned string,
because on the cloud plane a raised exception is a 500 for the user's whole turn.

Re-exported from `tools`; reaches back through `tools_ns.tools`.
"""

import re
from pathlib import Path

from .limits import _UNSET
from .ns import tools


def grep_code(
    pattern: str,
    extension=None,
    project_root=_UNSET,
    path: str | None = None,
    scope=None,
) -> str:
    """Search the codebase for *pattern* (substring or regex).

    Args:
        pattern:      Substring or regular expression to search for.
        extension:    Optional file extension filter. Every ordinary spelling works:
                      'py', '.py', '*.py', a comma list ('ts,tsx' or '*.ts,*.tsx'), a
                      real list, multi-dot forms ('.d.ts', 'tar.gz'), and '*' / '.*' /
                      '' to mean every file — which is also what omitting it does. An
                      argument that names no usable extension searches EVERYTHING
                      rather than nothing, so this filter can never hide a match.
        project_root: Override the project root (useful in tests).
        path:         Optional subdirectory to restrict the walk to, relative to the
                      project root ('frontend', 'src/components'). This is the move
                      FB-33 had no way to express: the same phrase that timed out
                      repo-wide is found in milliseconds under the right subtree.
                      A path escaping the root is REFUSED with a message.

    Returns:
        Up to 50 matching lines, each formatted as ``path/to/file.py:42: content``.

        EVERY non-plain-result outcome carries a marker AND the facts needed to read
        it — scope, files scanned, elapsed, and anything skipped:

        ``[no matches]``  the walk finished; nothing matched IN WHAT WAS SEARCHED.
        ``[timeout]``     the walk was cut short, or overran its budget. INCOMPLETE.
        ``[truncated]``   the 50-match cap was hit; more may exist.
        ``[error]``       bad regex, bad path, or no repo.

        None of these ever asserts that the pattern is absent from the repository —
        this function walks a pruned, optionally filtered, time-bounded subset and
        cannot know that. FB-33: it used to say "not found in the codebase" after a
        2s walk, and chat told a user their own UI string did not exist.

    CONTAINMENT. Nothing outside the project root is ever read. `os.walk` does not
    follow directory symlinks, but it DOES list symlinked FILES, and every candidate is
    therefore realpath-checked before it is opened — without that, a repo carrying
    `notes.txt -> ../../other-tenant/.env` (git stores symlinks, so this is a committable
    file) had its target printed into the answer. Skips are COUNTED and disclosed, never
    silent.

    ENGINE. The collection step prefers ripgrep (a real `rg` on PATH, else the Claude
    Code CLI answering as rg) and falls back to the bounded Python walk — per call,
    and silently — when rg is absent or rejects the pattern's dialect. The facts line
    names the engine when it is ripgrep, whose containment is native: it never follows
    symlinks, and its results say so. VARIC_GREP_ENGINE=python|rg|auto pins the choice.

    A `scope` (refscope.ReadScope) that is not a worktree scope selects a THIRD engine:
    `git grep` against a stream's branch, so a stream's chat searches the code that stream
    actually wrote instead of whatever branch the user's folder happens to be sitting on.
    That engine does not fall back to this one — see `_ref_grep`.

    NO EXCEPTION EVER ESCAPES. Every failure is a returned string; the caller is a model
    that must be able to read and act on the result, and on the cloud plane a raised
    exception is a 500 for the user's whole turn.
    """
    if scope is not None and not scope.reads_worktree:
        return tools._ref_grep(pattern, extension, path, scope)

    if project_root is None:
        return tools._NO_REPO_RESULT
    root = tools._get_project_root() if project_root is tools._UNSET else Path(project_root)

    # Validate and compile the regex.
    try:
        compiled = re.compile(pattern)
    except (re.error, TypeError, ValueError, RecursionError) as exc:
        return f'[error] Malformed regex pattern: {exc}'

    try:
        root = root.resolve()
    except Exception as exc:  # noqa: BLE001
        return f'[error] Could not resolve the project root: {exc}'

    search_root, scope_label, scope_error = tools._resolve_search_scope(root, path)
    if scope_error is not None:
        return scope_error

    # Normalise the extension filter.
    ext_filter = tools._normalise_extensions(extension)

    # The engine probe (a --version spawn, up to _RG_PROBE_TIMEOUT_S per candidate
    # against a hung impostor) is a once-per-process cost and must not be billed to
    # this search's budget or its reported elapsed — so it runs BEFORE the clock
    # starts. Found adversarially: a first-call probe inside the deadline burned
    # 5.0s of the 10s budget and inflated the facts line's elapsed to match.
    spec = tools._engine_spec()

    # Read ONCE. The engine's deadline and every message that names a budget must be
    # the same number — reading the module constant again at format time let a result
    # say "stopped by its 10s budget ... in 0.0s", which is two facts that cannot both
    # be true and is exactly the kind of internal contradiction R135 exists to forbid.
    budget = tools._GREP_TIMEOUT_SECONDS
    started = tools.time.monotonic()

    engine = ''
    collected = None
    if spec is not None:
        collected = tools._rg_collect(
            spec, pattern, search_root, root, ext_filter, budget, started + budget
        )
    if collected is not None:
        engine = 'ripgrep'
        results, timed_out, engine_died, files_scanned, skipped_unreadable = collected
        # Decided with FB-34: the rg engine does not count these two. Symlinked
        # files get a static disclosure instead of a census (rg never follows
        # them), and with no per-file byte clip nothing is ever clipped.
        skipped_outside = 0
        clipped_files = 0
    else:
        walked = tools._python_collect(compiled, search_root, root, ext_filter, budget)
        if isinstance(walked, str):
            return walked  # the walk's own [error], assembled where it failed
        (results, timed_out, files_scanned, skipped_unreadable, skipped_outside, clipped_files) = (
            walked
        )
        engine_died = False  # the walk runs in-process; it has no engine to lose

    elapsed = tools.time.monotonic() - started
    capped = len(results) >= tools._GREP_MAX_RESULTS
    # A walk stopped by its deadline OR by the match cap did not cover its target. And a
    # walk that overran the budget without tripping the deadline check (one blocking
    # operation — catastrophic regex backtracking on a single line, a slow mount) is not
    # allowed to call itself complete either: "Search completed … in 22.6s" against a 10s
    # budget was the most confident lie the first version of this fix could tell.
    overran = elapsed > budget
    # `covered` is about the WALK (did it reach the end of its target?), which is a
    # different question from whether it stayed inside its budget. A search that
    # overran on one pathological line still visited every file, and saying it "did
    # NOT finish walking" would be its own small lie — the marker carries the overrun.
    # An engine that died mid-stream, by contrast, provably did NOT reach the end.
    covered = not (timed_out or capped or engine_died)
    facts = tools._search_facts(
        files_scanned,
        scope_label,
        ext_filter,
        elapsed,
        covered,
        skipped_unreadable,
        skipped_outside,
        clipped_files,
        overran,
        engine,
    )
    return tools._grep_report(
        results,
        facts,
        tools._safe_echo(pattern),
        timed_out,
        overran,
        engine_died,
        capped,
        budget,
        tools._WALK_NARROWING,
    )


def _ref_grep(pattern: str, extension, path, scope) -> str:
    """grep_code against a stream's branch — `git grep <pattern> <ref>`, no checkout.

    Same contract as the checkout engine: every failure is a returned string, and no result
    ever claims coverage it did not have. Two differences, both deliberate:

      * IT NEVER FALLS BACK TO THE WORKING TREE. When neither regex dialect will run the
        pattern, the answer is a stated refusal. A silent fall-back would put the model back
        on `main` while the prompt tells it it is reading `runner/stream-19` — which is the
        original bug with a fix wrapped around it, and strictly worse than the bug because
        now there is a sentence vouching for the wrong tree.
      * the zero-match caveat is the BRANCH's, not the walk's: a committed tree has no
        dependency directories to skip, but it also cannot see uncommitted edits.
    """
    branch = scope.branch or scope.ref or 'this branch'
    if scope.state == scope.UNAVAILABLE:
        return (
            f"[error] This workstream's branch cannot be searched: {scope.detail} Nothing was "
            f"searched. Do NOT answer from the user's working checkout or from memory — "
            f'say the branch is unavailable and repeat the reason.'
        )
    try:
        re.compile(pattern)
    except (re.error, TypeError, ValueError, RecursionError) as exc:
        return f'[error] Malformed regex pattern: {exc}'

    pathspec, label = '', '.'
    if path is not None and str(path).strip() not in ('', '.', './'):
        clean, why = tools.refscope.normalise_path(path)
        if why:
            return (
                f"[error] Path '{tools._safe_echo(str(path))}': {why}. Give a subdirectory of "
                f"the project, e.g. 'frontend' or 'src/components'."
            )
        if not tools.refscope.dir_exists(scope, clean):
            return (
                f"[error] No directory '{tools._safe_echo(clean)}' on branch `{branch}`. Omit "
                f'`path` to search the whole branch, or check the spelling — this is not '
                f'evidence about the pattern.'
            )
        pathspec, label = clean, clean

    ext_filter = tools._normalise_extensions(extension)
    budget = tools._GREP_TIMEOUT_SECONDS
    started = tools.time.monotonic()
    collected = tools.refscope.grep_collect(
        scope,
        pattern,
        pathspec,
        budget,
        tools._GREP_MAX_RESULTS,
        keep=lambda rel: tools._matches_extension(rel, ext_filter),
    )
    if collected is None:
        return (
            f'[error] Git could not run this pattern against branch `{branch}` (neither '
            f'the Perl nor the POSIX regex dialect accepted it), so NOTHING was searched. '
            f'This is a tool failure, not a statement about the branch — and this search '
            f"does not fall back to the user's working folder, which is a different tree. "
            f'Try a simpler pattern (a plain substring is always safe).'
        )

    rows, timed_out, engine_died = collected
    results = [
        f'{tools._safe_rel(rel)}:{number}: {tools._defang_markers(tools._clip_line(line))}'
        for rel, number, line in rows
    ]
    elapsed = tools.time.monotonic() - started
    capped = len(results) >= tools._GREP_MAX_RESULTS
    overran = elapsed > budget
    covered = not (timed_out or capped or engine_died)
    # `files_scanned` and the skip counters are 0 and stay unprinted: `git grep` reports no
    # file census, exactly as ripgrep does not, and `_search_facts`' engine wording claims
    # coverage without a count rather than printing a number it cannot stand behind. Its
    # static "symlinked files were not searched" note is true here too — measured, not
    # assumed: a committed `link.txt -> /etc/passwd` yields no match for `passwd`.
    facts = tools._search_facts(
        0,
        label,
        ext_filter,
        elapsed,
        covered,
        0,
        0,
        0,
        overran,
        f'{tools.refscope.ENGINE_NAME} on {branch}',
    )
    narrowing = (
        f'branch `{branch}` as committed — an `extension` or `path` filter narrows '
        f"it further, and UNCOMMITTED edits in the user's working folder are not "
        f'visible to a branch search at all.'
    )
    return tools._grep_report(
        results,
        facts,
        tools._safe_echo(pattern),
        timed_out,
        overran,
        engine_died,
        capped,
        budget,
        narrowing,
    )
