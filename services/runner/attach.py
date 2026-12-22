"""Choosing how a cell's git worktree is attached, and refusing when it must not be.

Lifted verbatim out of `main._run_cell`. Four cases, and the order matters: a branch the
USER owns is attached read-only-ish with an explicit refusal path, a base-branch local
delivery forks from the base, an unborn HEAD falls back, and everything else takes the
generic worktree.

A sibling of main (see `main._seam_module`). Everything it needs from main is reached as
`main.<name>` so the tests' monkeypatches still land — `_attach_user_branch_worktree` and
`_git` are both patched in the suite.

`attach_refusal` is the point of the whole thing: when we will not touch a user's branch,
the job has to fail with OUR sentence rather than git's stderr, so the refusal is returned
alongside the worktree result instead of raising.
"""

import fcntl
import os
import re
import shutil
import subprocess
import sys

main = sys.modules['runner.main']
_gitfetch = main._seam_module('gitfetch')

# git's two spellings (2.42 changed the wording) of "another worktree has this branch".
_HELD = re.compile(r"'([^']+)' is already (?:used by worktree|checked out) at '([^']+)'")


def reason(fail_log: str) -> str:
    """What the ticket shows when the worktree could not be made. The job log keeps git's
    own words; the board gets a sentence a person can act on."""
    held = _HELD.search(fail_log or '')
    if not held:
        return fail_log
    return (
        f"This workstream's branch '{held.group(1)}' is checked out in {held.group(2)}, so "
        'the run could not start. Switch that folder to another branch, or finish the run '
        'using it, then run the ticket again.'
    )


def _job_gone(tag: str, job_id: str) -> bool:
    """Whether no runner process holds job `job_id`'s run lock (`_run_cell` takes it for
    the whole run, and the kernel drops it when the process dies, however it died)."""
    try:
        fd = os.open(f'/tmp/varic-run{tag}-{job_id}.lock', os.O_RDWR | os.O_CREAT, 0o644)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def _linked_worktrees() -> list[tuple[str, str]]:
    """`(path, ref)` of every LINKED worktree. The first porcelain block is the main
    working tree (the user's own folder on a local project) and is never returned."""
    out = main._git(['worktree', 'list', '--porcelain'], check=False).stdout
    found = []
    for block in (out if isinstance(out, str) else '').split('\n\n')[1:]:
        fields = dict(ln.split(' ', 1) for ln in block.splitlines() if ' ' in ln)
        if 'worktree' in fields:
            found.append((fields['worktree'], fields.get('branch', '')))
    return found


def clear_stale_runner_worktrees(branch: str, worktree_path: str) -> None:
    """Remove what a run that died left registered, so this one can check `branch` out.

    A run killed mid-ticket (the app quit, the box rebooted) leaves `/tmp/varic-worktree*`
    registered with the stream's branch checked out in it. The ticket comes back under a
    NEW job id, so a new path, and `git worktree add` refuses: "already used by worktree".
    Every later ticket of that stream then blocks the same way.

    Only ever touches a worktree that is all of: linked (never the main working tree);
    directly under the runner's worktree home (or /tmp, its old one) with the runner's own name for THIS `VARIC_TAG`; holding this
    run's branch (or sitting at this run's own path, whose lock this process holds); and
    whose job's run lock nobody holds. A worktree the user made, or one a live runner job
    is using, fails one of those and is left alone.
    """
    tag = os.getenv('VARIC_TAG', '')
    homes = _homes()
    own = os.path.realpath(worktree_path)
    run_name = re.compile(rf'varic-worktree{re.escape(tag)}-(\d+)')
    linked = _linked_worktrees()
    for path, ref in linked:
        real = os.path.realpath(path)
        named = run_name.fullmatch(os.path.basename(real))
        if not named or os.path.dirname(real) not in homes:
            continue
        if real != own and (ref != f'refs/heads/{branch}' or not _job_gone(tag, named.group(1))):
            continue
        print(f'[varic-runner] Removing the worktree a dead run left behind: {path}', flush=True)
        # The dead run's per-ticket sub-worktrees and their `<branch>-t-<ticket>` branches
        # go with it: `worktree add -b` refuses a branch that already exists.
        sub_prefix = os.path.join(os.path.dirname(real), f'varic-wt{tag}-{named.group(1)}-')
        for sub, sub_ref in linked:
            if os.path.realpath(sub).startswith(sub_prefix) and sub_ref.startswith(
                f'refs/heads/{branch}-t-'
            ):
                _remove(sub)
                main._git(['branch', '-D', sub_ref[len('refs/heads/') :]], check=False)
        _remove(path)
    main._worktree_home.unlock_dead()
    main._git(['worktree', 'prune'], check=False)


def clear_project_worktrees() -> None:
    """Remove every worktree this runner left in the repository it is standing in: the
    project was deleted with a ticket running, its runner is stopped, and nothing will
    ever come back for them (`python -m runner.clear_worktrees`).

    Only ever touches a worktree that is all of: linked to THIS repository (never the main
    working tree); directly under the runner's worktree home (or /tmp, its old one) with one of the runner's two names for THIS
    `VARIC_TAG` -- a run's `varic-worktree<tag>-<job>` or its per-ticket
    `varic-wt<tag>-<job>-<ticket>`; and whose job's run lock nobody holds. A worktree the
    user made fails the first two wherever it is; one a live job is using (another project
    on the same folder) fails the third. Branches are left: they are the work.
    """
    tag = re.escape(os.getenv('VARIC_TAG', ''))
    homes = _homes()
    run_name = re.compile(rf'varic-worktree{tag}-(\d+)|varic-wt{tag}-(\d+)-.+')
    for path, _ref in _linked_worktrees():
        real = os.path.realpath(path)
        named = run_name.fullmatch(os.path.basename(real))
        if not named or os.path.dirname(real) not in homes:
            continue
        if not _job_gone(os.getenv('VARIC_TAG', ''), named.group(1) or named.group(2)):
            continue
        print(f"[varic-runner] Removing a deleted project's worktree: {path}", flush=True)
        _remove(path)
    main._worktree_home.unlock_dead()
    main._git(['worktree', 'prune'], check=False)


def _homes() -> set:
    """Where the runner's worktrees live (`worktree_home.home`), and /tmp, where they did."""
    return {os.path.realpath('/tmp'), os.path.realpath(main._worktree_home.home())}


def _remove(path: str) -> None:
    main._git(['worktree', 'remove', '--force', '--force', path], check=False)  # locked
    shutil.rmtree(path, ignore_errors=True)


def _branch_checked_out(clone_dir: str, branch: str) -> bool:
    """True if `branch` is checked out in any worktree of clone_dir (so we must not move it)."""
    out = subprocess.run(
        ['git', '-C', clone_dir, 'worktree', 'list', '--porcelain'], capture_output=True, text=True
    ).stdout
    return f'branch refs/heads/{branch}' in out


def _attach_user_branch_worktree(
    branch: str,
    worktree_path: str,
    is_local_delivery: bool,
    cwd: str | None = None,
    github_token: str = '',
):
    """Put a worktree on a branch the USER owns. -> (CompletedProcess, refusal or None).

    Never `-B`: it resets the branch to the base and orphans the commits the run was asked
    to build on. Two safe shapes: the ref exists locally (attach as it stands), or only
    origin has it (`-b` creates the local ref at the remote tip). Anything else is a
    refusal: a missing branch was deleted or renamed, and one is never invented for it.

    A cloud clone refreshes only its default branch, so the local ref is first
    fast-forwarded from origin; a refused fast-forward is ignored and the local ref used,
    and the push fails loudly if origin really diverged.
    """

    def g(*args):
        return (
            main._git(['-C', cwd, *args], check=False)
            if cwd
            else main._git(list(args), check=False)
        )

    if _branch_checked_out(cwd or '.', branch):
        refusal = (
            f"REFUSED: '{branch}' is checked out in your repo, so varic cannot work on it "
            f'without disturbing your working tree. Switch to another branch and re-run, or '
            f"create a stream that uses varic's own branch."
        )
        return subprocess.CompletedProcess([], 1, '', refusal), refusal

    if not is_local_delivery:
        # Fast-forward-only refresh of the local ref. Non-ff → non-zero → deliberately ignored.
        ff = _gitfetch.fetch(f'{branch}:{branch}', token=github_token, cwd=cwd)
        if ff.returncode != 0:
            print(
                f"[varic-runner] Note: could not fast-forward local '{branch}' from origin "
                f'(it may have diverged); using the local ref. The push will refuse if origin '
                f'really moved.',
                flush=True,
            )

    if g('rev-parse', '--verify', f'refs/heads/{branch}').returncode == 0:
        print(
            f"[varic-runner] Working on your branch '{branch}' (attaching, not resetting).",
            flush=True,
        )
        return g('worktree', 'add', worktree_path, branch), None

    if not is_local_delivery:
        _gitfetch.fetch(branch, token=github_token, cwd=cwd)
    if g('rev-parse', '--verify', f'origin/{branch}').returncode == 0:
        print(
            f"[varic-runner] Working on your branch '{branch}' from origin "
            f'(creating the local ref at its tip).',
            flush=True,
        )
        return g('worktree', 'add', '-b', branch, worktree_path, f'origin/{branch}'), None

    refusal = (
        f"REFUSED: branch '{branch}' no longer exists locally or on origin — it may have been "
        f'deleted or renamed. varic will not invent a branch in its place.'
    )
    return subprocess.CompletedProcess([], 1, '', refusal), refusal


def attach_worktree(
    *,
    branch: str,
    worktree_path: str,
    user_owned_branch: bool,
    use_base_branch: bool,
    is_local_delivery: bool,
    fork_base: str,
    cred_default_branch: str,
    github_token: str = '',
) -> tuple[object, object]:
    """Return (worktree_result, attach_refusal). Every argument was a local of _run_cell."""
    # FB-27/FB-30 refusal message: set when we will not touch the user's branch. Short-circuits
    # the generic worktree fallback below so the job fails with OUR reason, not git's stderr.
    attach_refusal = None
    clear_stale_runner_worktrees(branch, worktree_path)

    if user_owned_branch:
        worktree_result, attach_refusal = main._attach_user_branch_worktree(
            branch, worktree_path, is_local_delivery, github_token=github_token
        )
    elif use_base_branch and is_local_delivery:
        # Local mode: no origin to fetch. Resolve the base from LOCAL refs BY NAME — never the
        # symbolic HEAD (which is wherever the user's checkout happens to sit). A Stream must
        # branch off its own accumulating ref or the fork base ref, never the user's working
        # state. Prefer local refs/heads/{branch}, then refs/heads/{fork_base}, else HEAD as a
        # last resort (warn loudly): local-clone safety.
        if (
            main._git(['rev-parse', '--verify', f'refs/heads/{branch}'], check=False).returncode
            == 0
        ):
            base_point = f'refs/heads/{branch}'
        elif (
            main._git(['rev-parse', '--verify', f'refs/heads/{fork_base}'], check=False).returncode
            == 0
        ):
            base_point = f'refs/heads/{fork_base}'
        else:
            remote_base = main._unborn_head_fallback(
                [f'refs/remotes/origin/{branch}', f'refs/remotes/origin/{fork_base}']
            )
            if remote_base:
                # Fetched empty-repo clone: HEAD unborn, origin has the commits.
                print(f'[varic-runner] Unborn HEAD — using {remote_base} as the base.', flush=True)
                base_point = remote_base
            else:
                print(
                    f'[varic-runner] WARNING: neither {branch} nor {fork_base} exists '
                    f"as a local ref; falling back to HEAD (the user's checkout). Base may "
                    f'be unexpected.',
                    flush=True,
                )
                base_point = 'HEAD'
        worktree_result = main._git(
            ['worktree', 'add', '-B', branch, worktree_path, base_point], check=False
        )
    elif use_base_branch:
        # Reuse the accumulating base branch across dependency levels. Prefer the remote
        # copy (survives runner restarts); create off origin/{fork_base} on the first claim.
        _gitfetch.fetch(branch, token=github_token)
        if main._git(['rev-parse', '--verify', f'origin/{branch}'], check=False).returncode == 0:
            worktree_result = main._git(
                ['worktree', 'add', '-B', branch, worktree_path, f'origin/{branch}'], check=False
            )
        else:
            _gitfetch.fetch(fork_base, token=github_token)
            base_ref = f'origin/{fork_base}'
            base_point = (
                base_ref
                if main._git(['rev-parse', '--verify', base_ref], check=False).returncode == 0
                else 'HEAD'
            )
            worktree_result = main._git(
                ['worktree', 'add', '-B', branch, worktree_path, base_point], check=False
            )
    else:
        # HEAD normally resolves; on an unborn HEAD with a fetched origin (empty-repo
        # clone that gained commits remotely) base off the remote default instead.
        base_point = (
            main._unborn_head_fallback([f'refs/remotes/origin/{cred_default_branch}']) or 'HEAD'
        )
        worktree_result = main._git(
            ['worktree', 'add', '-b', branch, worktree_path, base_point], check=False
        )
    return worktree_result, attach_refusal
