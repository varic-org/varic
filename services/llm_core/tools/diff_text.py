"""The words `get_diff` is described and answered in. Pure text: no git, no host.

Two callers say them: the Claude harness's in-process tool (`harnesses/claude/tools.py`,
which imports these back under its old names) and the backend's chat Review
(`devtools/chat_review.py`), which may not import a harness. One address, so a review
reads the same description and the same sentences whichever way the tool reached it.
"""

DESCRIPTION = (
    'Read what this workstream changed: the diff of its work branch against its target '
    'branch, taken from the merge-base. Call it with NO path for the changed-file '
    'summary — every changed file with its status and line counts. Call it again with '
    "`path` set to one of those exact paths to read that file's unified patch. This is "
    'the ONLY authoritative view of the change under review: read_file and grep_code see '
    'the checked-out working tree, which is not the branch you are reviewing.'
)

# A patch the size of file_patch's own cap (400k chars) is a quarter of a context window
# spent on one file. Bounded again here, for the model's copy only — the pane still serves
# the full patch — and the truncation SAYS so rather than trailing off mid-hunk.
PATCH_CHARS = 60_000

STALE = (
    '[stale] The branch moved while this review was running (it is now at {sha}), so this '
    'patch was NOT produced. Reviewing a second snapshot against findings you drew from '
    'the first would let you report on code that is no longer there. Do not retry: finish '
    'with what you have already read, and say in your answer that the branch moved.'
)


def summary_text(out: dict) -> str:
    """The changed-file list, as the model reads it. A non-`ready` state is the pane's own
    sentence, labelled — "this workstream shipped" and "the branch is not on this machine" are
    ANSWERS, and returning an empty list for either would read as "nothing changed"."""
    if out.get('state') != 'ready':
        return f'[{out.get("state") or "unavailable"}] {out.get("detail") or ""}'.strip()
    files = out.get('files') or []
    lines = [
        f'{len(files)} changed file(s) on `{out.get("head_ref") or "?"}` vs '
        f'`{out.get("base_ref") or "?"}` '
        f'(+{out.get("additions", 0)} -{out.get("deletions", 0)}):'
    ]
    for f in files:
        size = 'binary' if f['binary'] else f'+{f["additions"]} -{f["deletions"]}'
        was = f' (was {f["old_path"]})' if f['old_path'] else ''
        lines.append(f'  {f["status"]:<8} {f["path"]}{was}  {size}')
    if out.get('files_truncated'):
        lines.append(
            f'[truncated] This workstream changed more than {len(files)} files; only '
            f'the first {len(files)} are listed. Say so in your review.'
        )
    lines.append('Call get_diff again with `path` set to one of these paths for its patch.')
    return '\n'.join(lines)
