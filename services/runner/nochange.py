"""A ticket the repository already satisfies: DONE with the worker's reason, never BLOCKED.

Zero diff is ambiguous. It is a finished ticket ("main.tsx already renders the new App"),
and it is a broken run: a rejected key, an agent that never ran, a marker nobody parsed.
Reading every zero diff as failure re-rolled, forced the fast path and then blocked a
ticket that needed nothing. Reading it as success would hide every broken run behind a
clean "done". So the worker has to SAY so, with a reason, on a tree it left clean — and
anything less still takes the re-roll -> fast-path -> BLOCKED ladder. A bare IMPLEMENTED
marker over no edit is "anything less": the AI claiming done is not evidence.

A sibling of main (see `main._seam_module`); main is reached as `main.<name>`.
"""

import re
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


CLAIMED = '⚠ the AI said it implemented this, but no file changed'
UNSAVED = '⚠ the AI edited files but they could not be committed — not retried: '
HOOK = "⚠ the repo's git hooks rejected the commit: "
MESSAGE = "⚠ the repo's commit-msg hook rejected the message: "
TOOL = "⚠ a tool the repo's {hook} hook needs is missing: "
# The AI's own `git commit` dying in a hook that cannot run, as the hook runner prints it:
# husky's summary line, or the shell's "not found" / a missing helper inside a hook script.
_CANNOT_RUN = re.compile(
    r'husky - (?P<a>[\w-]+) (?:script failed|hook exited with code) \(?(?:code )?12[67]'
    r'|(?:\.husky|\.githooks|\.git-hooks|\.git/hooks)/(?:_/)?(?P<b>[\w-]+): (?:line )?\d+: '
    r'(?:[^\s:]+: (?:command )?not found|\.: cannot open|[^\s:]*husky\.sh: No such file)'
)


def reason(lines: list[str], model, failed: tuple, cwd: str) -> tuple[str, str]:
    """(error_kind, message) for a zero-diff run whose reason is not the AI's own note, else
    ('', ''). `failed`: the runner's commit on the AI's behalf, as `commit_failed` said."""
    kind, why = main._classify_stream_failure(lines, model)
    if kind == 'infra':
        return kind, why
    return failed or cannot_run(lines)


def cannot_run(lines: list[str]) -> tuple[str, str]:
    """('infra', note) when the AI's own commit died in a hook that cannot run (exit 126/127,
    a missing helper): a re-roll would hit the same wall and bill again."""
    text = '\n'.join(lines).replace('\\n', '\n')
    found = _CANNOT_RUN.search(text)
    if not found:
        return '', ''
    line = text[text.rfind('\n', 0, found.start()) + 1 : found.end()]
    return 'infra', TOOL.format(hook=found['a'] or found['b']) + main._worktree_home.tail(line)


def commit_failed(kind: str, hook: str, out: str) -> tuple[str, str]:
    """A failed commit's (error_kind, note), from `worktree_home.commit`. A hook refusing the
    change, or the message, is the AI's to fix as a developer would: 'agent', re-rolled with
    the hook's words and its edits kept. Anything else is 'infra': a re-roll would only bill
    again. Never done either way."""
    if kind != 'agent':
        return kind, UNSAVED + out
    return kind, (MESSAGE if hook == 'commit-msg' else HOOK) + out


def hook_rejected(result) -> bool:
    return result.error_kind == 'agent' and (
        result.notes.startswith((HOOK, MESSAGE)) or refused(result)
    )


def refused(result) -> bool:
    """`commit_guard` refused what the AI committed: its commit stays, the re-roll fixes it."""
    g = main._commit_guard
    return result.notes.startswith((g.CONFIG_NOTE, g.EMPTY_NOTE)) or 'got past it)' in result.notes


def redo(result, context_pack: str) -> str:
    """The re-roll's context: what the repo's hook rejected, when that is why it blocked."""
    if not hook_rejected(result):
        return context_pack
    if refused(result):
        return (
            f'THE RUNNER REFUSED YOUR COMMIT: {result.notes}\nYour commit is still on the branch. '
            'Undo any change to hook, lint, format or commit-message config, make the change the '
            f'ticket asks for, and commit again. {main._worktree_home.HOOK_RULE}\n\n{context_pack}'
        )
    if result.notes.startswith(MESSAGE):
        return (
            "YOUR COMMIT MESSAGE WAS REJECTED BY THE REPO'S commit-msg HOOK. Your edits are still\n"
            "in the working tree. Write a message in this repo's convention (its commitlint\n"
            'config, its recent `git log`), keeping the ticket key, and put it in the RESULT\n'
            f'block\'s "commit_message". The hook said:\n{result.notes.removeprefix(MESSAGE)}\n'
            f'{main._worktree_home.HOOK_RULE}\n\n{context_pack}'
        )
    return (
        "YOUR LAST COMMIT WAS REJECTED BY THE REPO'S OWN GIT HOOKS. Your edits are still in the\n"
        f'working tree. The hook said:\n{result.notes.removeprefix(HOOK)}\n'
        f'Fix what it reports, then commit again. {main._worktree_home.HOOK_RULE}\n\n'
        f'{context_pack}'
    )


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
