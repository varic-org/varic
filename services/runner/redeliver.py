"""The `deliver` merge-op: send a finished workstream's work to GitHub again -- as it
stands, or under a different name (Push under a different name). No model runs.

A sibling of `main` like `mergecell` (see `main._seam_module`): names from main are reached as
`main.<name>` so the tests' patches on main reach this code.
"""

import shutil
import subprocess
import sys
import tempfile

main = sys.modules['runner.main']


def _has_branch(clone_dir: str, name: str) -> bool:
    return (
        subprocess.run(
            ['git', '-C', clone_dir, 'show-ref', '--verify', '--quiet', f'refs/heads/{name}'],
            capture_output=True,
        ).returncode
        == 0
    )


def _rename_local(clone_dir: str, old: str, new: str) -> tuple[bool, str]:
    """The workstream now lives under `new`: the next run attaches to that name and must
    find these commits there. `git branch -m` carries the branch, its reflog and any
    worktree that has it checked out, and refuses -- never overwrites -- a `new` that
    exists. `(renamed, git's words when not)`."""
    moved = subprocess.run(
        ['git', '-C', clone_dir, 'branch', '-m', old, new], capture_output=True, text=True
    )
    return moved.returncode == 0, moved.stderr.strip()


def deliver_again(data: dict, clone_dir: str, creds: dict | None, server=None) -> dict:
    """The `deliver` op: a run finished its work but its push or pull request was refused,
    and the person asked for the delivery again. Exactly the delivery a finished run makes
    (`deliver_to_github`), on the branch as it stands — nothing is checked out, no model runs.

    `deliver_as` (claimed only by a runner advertising `deliver-as`): GitHub refused the
    branch's NAME, so the same commits go out under this one, the pull request opens from
    it, and the local branch takes the name too -- as soon as the push lands, even when the
    pull request then fails, because GitHub now holds the work under the new name. A name a
    local branch already uses is refused before anything is pushed; one this computer already
    renamed to (an attempt whose result never reached the server) is pushed as itself."""
    token = (creds or {}).get('github_token') or ''
    repo = (creds or {}).get('github_repo') or ''
    if not (token and repo):
        return {
            'outcome': 'failed',
            'note': 'GitHub is not connected for this project, so there is nowhere to deliver to.',
        }
    deliver_as = data.get('deliver_as') or ''
    branch, remote_branch = data['base_branch'], deliver_as
    if deliver_as and _has_branch(clone_dir, deliver_as):
        if _has_branch(clone_dir, branch):
            return {
                'outcome': 'failed',
                'failure_kind': 'name_taken',
                'note': f'A branch named {deliver_as} already exists on this computer. '
                'Pick another name.',
            }
        branch, remote_branch = deliver_as, ''
    scratch = tempfile.mkdtemp(prefix='varic-deliver-')  # holds the askpass script only
    try:
        status, notes, error, pr_url = main._delivery_mod.deliver_to_github(
            status='done',
            branch=branch,
            worktree_path=scratch,
            data=data,
            ticket_ids=data.get('ticket_ids') or [],
            delivery_mode=data.get('delivery_mode') or 'pr',
            is_local_delivery=bool(main.LOCAL_REPO),
            pr_base=main._creds.default_branch(data, clone_dir),
            has_github_creds=True,
            cred_github_token=token,
            cred_github_repo=repo,
            cred_default_branch=main._creds.default_branch(creds, clone_dir),
            cwd=clone_dir,
            remote_branch=remote_branch,
            server=server,
        )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    out = {'outcome': 'delivered', 'pr_url': pr_url}
    note = main._delivery_mod._pr_author.note_in(notes)
    if note:
        out['pr_note'] = note
    if status != 'done':
        out = {'outcome': 'failed', 'note': main._sanitize(error[1] if error else notes[-1])}
        if error and len(error) > 2:
            out.update(failure_kind=error[2], server_text=error[3])
    pushed = status == 'done' or out.get('failure_kind') == 'pull_request'
    if not (deliver_as and pushed):
        return out
    if remote_branch:
        renamed, said = _rename_local(clone_dir, branch, deliver_as)
        if not renamed:
            return {
                'outcome': 'failed',
                'note': main._sanitize(
                    f'Pushed as {deliver_as}, but the branch on this computer could not take '
                    f'that name: {said}'
                ),
            }
    return {**out, 'delivered_as': deliver_as}
