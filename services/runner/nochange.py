"""A ticket the repository already satisfies: DONE with the worker's reason, never BLOCKED.

Zero diff is ambiguous. It is a finished ticket ("main.tsx already renders the new App"),
and it is a broken run: a rejected key, an agent that never ran, a marker nobody parsed.
Reading every zero diff as failure re-rolled, forced the fast path and then blocked a
ticket that needed nothing. Reading it as success would hide every broken run behind a
clean "done". So the worker has to SAY so, with a reason, on a tree it left clean — and
anything less still takes the re-roll -> fast-path -> BLOCKED ladder.

A sibling of main (see `main._seam_module`); main is reached as `main.<name>`.
"""

import subprocess
import sys

main = sys.modules['runner.main']

STATUS = 'NOTHING_TO_CHANGE'

PROMPT = (
    'If the repository ALREADY satisfies the ticket and you verified that by reading the\n'
    'relevant files, change nothing and output this instead, naming what you checked:\n'
    '<<<RESULT>>>\n'
    '{"status":"NOTHING_TO_CHANGE","files":[],"notes":"<what you checked>"}\n'
    '<<<END>>>\n\n'
)


def accepted(payload, lines: list[str], cwd: str, model) -> str:
    """The worker's reason when its claim of "nothing to change" holds, else ''.

    Holds only when the claim is explicit, its reason is real (not empty, not the
    prompt's placeholder), the stream shows no infra failure, and the tree is clean —
    a claim over uncommitted edits is work, and is never thrown away as a no-op."""
    payload = payload or {}
    notes = payload.get('notes')
    if (
        payload.get('status') != STATUS
        or not isinstance(notes, str)
        or not notes.strip()
        or main._degenerate.is_template(payload)
        or main._classify_stream_failure(lines, model)[0] == 'infra'
    ):
        return ''
    dirty = subprocess.run(
        ['git', '-C', cwd, 'status', '--porcelain'], capture_output=True, text=True, check=False
    )
    return notes.strip() if dirty.returncode == 0 and not dirty.stdout.strip() else ''


def job_status(batch, commit_count: int, ended: bool, job_id, branch: str) -> str:
    """A per-job-branch job's status. Commits made means done. NO commits is an aborted run
    -- unless every ticket ended done and none blocked: then the tickets needed nothing
    (or were already on the branch), and a job reading `failed` with a blank error under a
    ticket reading done was the contradiction this replaces."""
    if commit_count > 0 and not ended:
        return 'done'
    if commit_count == 0 and batch.done and not batch.blocked and not ended:
        print(f'[varic-runner] Job {job_id}: nothing to change, nothing delivered.')
        return 'done'
    if commit_count == 0:
        print(
            f"[varic-runner] Job {job_id} produced no commits on '{branch}' — treating as failed."
        )
    return 'failed'
