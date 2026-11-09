"""What a search ACTUALLY did, and the sentences that report it.

The R135 layer: `_scope_phrase` and `_search_facts` state coverage without ever
presenting an intention as an achievement, `_budget_reason` tells the three different
incompletions apart (deadline, overrun, dead engine), and `_grep_report` assembles ONE
result from the engine-neutral outcome flags.

It is engine-neutral on purpose. All three engines — the Python walk, ripgrep, and
`git grep` against a branch — report through these exact sentences, because a second
copy of this wording is a second set of promises that will drift, and the whole point
is that a result can never claim coverage it did not have.

Re-exported from `tools`; reaches back through `tools_ns.tools`.
"""

from .ns import tools


def _scope_phrase(label: str, ext_filter) -> str:
    """The scope that was REQUESTED — never presented as the scope that was reached."""
    where = 'the whole project' if label == '.' else f"'{label}/'"
    what = 'all text files' if not ext_filter else 'files ending ' + ', '.join(sorted(ext_filter))
    return f'{what} under {where}'


def _budget_reason(timed_out: bool, budget: int, died: bool = False) -> str:
    """Why a search is being reported as incomplete — cut short, over its budget, or
    orphaned by its engine.

    Three genuinely different failures. `timed_out` is the deadline firing between
    operations, which is the design working. `overran` is one operation blocking past
    the deadline (catastrophic regex backtracking, a slow mount) — the walk may have
    finished, but the result took longer than the budget promised and must not be
    presented as an ordinary complete search. `died` is the rg process exiting
    mid-stream (an outside kill, a crash, exit 2 after partial output): blaming the
    budget for that put "stopped by its 10s time budget" next to "in 0.5s" — two
    facts that cannot both be true, found adversarially — and hid the one signal
    (engine death vs budget exhaustion) a transcript reader needs to tell apart.
    """
    if died:
        return 'was cut short when the search engine exited before finishing'
    if timed_out:
        return f'was stopped by its {budget}s time budget'
    return f'overran its {budget}s time budget inside a single operation'


def _search_facts(
    scanned: int,
    label: str,
    ext_filter,
    elapsed: float,
    covered: bool,
    unreadable: int,
    outside: int,
    clipped: int,
    overran: bool = False,
    engine: str = '',
) -> str:
    """One sentence of what the search ACTUALLY did.

    The distinction `complete` carries is the whole point of the exercise: a walk that
    covered its target and a walk that stopped part-way are different facts, and the
    first version of this fix printed the requested scope for both — "scanned 2 file(s)
    — all text files under the whole project" when it had scanned 2 of 6. Naming an
    intention as though it were an achievement is the FB-33 defect in miniature.

    `engine` is '' for the Python walk (whose wording below is pinned byte-for-byte
    by the gate) and the engine's name otherwise. The ripgrep wording differs in one
    forced way: rg cannot count the files it searched — its --json begin/end events
    fire only for files WITH matches, and the summary stats aggregate that same
    subset (measured: a 4-file directory reports searches=2 when 2 files matched).
    Printing that number as "scanned N file(s)" would be the FB-33 defect wearing a
    new engine, so the rg heads claim coverage and never a count.
    """
    target = tools._scope_phrase(label, ext_filter)
    if engine:
        if not covered:
            head = f'covered only part of {target} — it was stopped before finishing'
        elif overran:
            # Same reasoning as the walk's overran head below: a coverage claim
            # inside a message headed INCOMPLETE ("covered X" next to "more may
            # exist in files that were never reached") is a contradiction the
            # reader has to resolve. Neutral; the marker carries the overrun.
            head = f'searched {target}'
        else:
            head = f'covered the complete set of {target}'
    elif not covered:
        head = f'scanned {scanned} file(s) — part of {target}, which it did NOT finish walking'
    elif overran:
        # It DID reach the end of the walk, so "did not finish" would be false — but
        # "the complete set" inside a message headed INCOMPLETE is a contradiction the
        # reader has to resolve, and the whole point of these strings is that they do
        # not make the reader guess. Neutral, and the marker carries the overrun.
        head = f'scanned {scanned} file(s) across {target}'
    else:
        head = f'scanned {scanned} file(s), the complete set of {target}'
    notes = []
    if unreadable:
        notes.append(f'{unreadable} file(s)/directory(ies) could not be read and were skipped')
    if outside:
        notes.append(f'{outside} symlink(s) pointing outside the project were skipped')
    if clipped:
        notes.append(
            f'{clipped} file(s) were searched only to the first '
            f'{tools._GREP_MAX_FILE_BYTES // (1024 * 1024)} MiB'
        )
    if engine:
        # Static, counter-free, and always true: rg never follows symlinks. The
        # Python walk counts the ones pointing outside instead; a count this engine
        # cannot produce is disclosed as a fact about the engine, not faked.
        notes.append('symlinked files were not searched')
    tail = f'; {"; ".join(notes)}' if notes else ''
    suffix = f' ({engine})' if engine else ''
    return f'{head}, in {elapsed:.1f}s{suffix}{tail}'


#: The clause that explains what a zero-match result IS NOT. Parametrised because the ref
#: engine searches a different thing: a committed tree prunes nothing (there is no
#: node_modules to skip) but cannot see uncommitted edits, and reciting the walk's caveats
#: over a branch search would be this module's own defect — a scope sentence that describes
#: an intention rather than what happened.
_WALK_NARROWING = (
    'repository — dependency and build directories are skipped, and any '
    '`extension` or `path` filter narrows it further.'
)


def _grep_report(
    results, facts, echo, timed_out, overran, engine_died, capped, budget, narrowing
) -> str:
    """Assemble ONE search's user-facing result from the engine-neutral outcome flags.

    Extracted so every engine — the Python walk, ripgrep, and the git-ref search — reports
    through the same sentences. This is the FB-33 / R135 wording, and a second copy of it is
    a second set of promises that will drift: the whole point is that a result can never claim
    coverage it did not have, whichever engine produced it."""
    # Each outcome states WHAT WAS SEARCHED — facts FIRST, the echoed pattern after them —
    # and none of them states what the repository contains.
    if (timed_out or overran or engine_died) and not results:
        # The tail depends on WHICH failure it was. A deadline-stopped walk (and a dead
        # engine) left files unvisited; an overrun walk may have visited them all and
        # simply cost too much. Saying "the rest of the tree was never reached" about a
        # walk that finished would be its own false statement, inside the message that
        # exists to stop those.
        tail = (
            'and the rest of the tree was never reached. The text may well exist in '
            'the files that were not scanned.'
            if (timed_out or engine_died)
            else 'and although the walk did finish, one operation consumed the whole '
            'budget, so this result cost far more than it should have.'
        )
        return (
            f'[timeout] INCOMPLETE — the search {tools._budget_reason(timed_out, budget, engine_died)}. It '
            f"{facts}, with 0 matches so far for the pattern '{echo}', {tail} Re-run with "
            f'`path` set to a likely subdirectory (far cheaper than a whole-repo walk) — '
            f"do NOT report this as 'not found'."
        )

    output_lines = results[:]
    if timed_out or overran or engine_died:
        output_lines.append(
            f'[timeout] INCOMPLETE — the search {tools._budget_reason(timed_out, budget, engine_died)} after it '
            f'{facts}. The matches above '
            f'are partial; more may exist in files that were never reached. Re-run with '
            f'`path` set to narrow the walk.'
        )
    elif capped:
        output_lines.append(
            f'[truncated] Showing the first {tools._GREP_MAX_RESULTS} matches — the search stopped '
            f'at the {tools._GREP_MAX_RESULTS}-match cap. It {facts}. More matches may exist.'
        )

    elif results:
        # THE PATH THAT HAD NO DISCLOSURE AT ALL. `facts` was computed and then dropped
        # whenever the search matched something, so a result that skipped two symlinks,
        # failed to read a directory and clipped a 2 MiB file looked exactly like a
        # clean, total search. A partial search that finds something is still a partial
        # search — this is FB-33's own failure mode, and it was sitting inside the fix.
        # (The no-results branch below carries the same facts in its own wording.)
        output_lines.append(f'[scope] The search {facts}.')

    if not output_lines:
        return (
            f'[no matches] The search {facts}, and found 0 matches for the pattern '
            f"'{echo}'. That is the result FOR WHAT WAS SEARCHED, not a statement about the "
            f'{narrowing} Before telling the user the text is absent, '
            f'widen the search: drop the extension filter, change or drop `path`, or try a '
            f'shorter / less exact fragment of the string.'
        )

    return '\n'.join(output_lines)
