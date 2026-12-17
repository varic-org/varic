import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

DIR = Path('.varic') / 'worktrees'
LINK = 'gitdir: ../../../.git/worktrees/'
WORK = '/work/app'
# git inside the sandbox would record the tree under /work/app; enter() writes the host's path, and
# the lock keeps a git on the other side (where that path does not exist) from pruning it.
LOCKED = 'a varic chat works here'
SAFE = {'core.hooksPath': os.devnull, 'core.fsmonitor': 'false', 'protocol.allow': 'never',
        'submodule.recurse': 'false'}  # fmt: skip
ENV = {'GIT_CONFIG_COUNT': str(len(SAFE)), 'GIT_NO_LAZY_FETCH': '1', 'GIT_ALLOW_PROTOCOL': 'none'}
for _i, (_k, _v) in enumerate(SAFE.items()):
    ENV |= {f'GIT_CONFIG_KEY_{_i}': _k, f'GIT_CONFIG_VALUE_{_i}': _v}


def git(cwd, *args):
    done = subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, encoding='utf-8',
                          env={**os.environ, **ENV}, stdin=subprocess.DEVNULL, timeout=120,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))  # fmt: skip
    if done.returncode:
        raise RuntimeError(f'git {args[0]}: {(done.stderr or done.stdout).strip()[-300:]}')
    return done.stdout.strip()


def whole(tree):
    try:
        link = tree.joinpath('.git').read_text()
    except OSError:
        return False
    meta = tree / link.removeprefix('gitdir:').strip()
    return link.startswith(LINK) and meta.joinpath('varic-base').exists()


def _forget(repo, name, host):
    """Drop git's record of this chat's tree, deleted by hand, and only of it. Never a prune: in a
    container every tree the host recorded looks gone, and on the host every tree the container
    recorded does, the person's own included."""
    ours = {
        f'{p}/{DIR.as_posix()}/{name}/.git'.replace('\\', '/')
        for p in (repo, repo.resolve(), host, WORK)
    }
    for gitdir in (repo / '.git' / 'worktrees').glob('*/gitdir'):
        if gitdir.read_text().strip().replace('\\', '/') in ours:
            shutil.rmtree(gitdir.parent)


def enter(repo, name, host):
    """Make the chat's worktree: a new branch from HEAD, or carry on from its kept branch.
    `host`: the repo's path on the host, as git there records it."""
    repo, branch = Path(repo), f'varic/{name}'
    tree = repo / DIR / name
    if tree.exists() and not whole(tree):
        shutil.rmtree(tree)
    if not tree.exists():
        _forget(repo, name, host)
    if git(repo, 'for-each-ref', f'refs/heads/{branch}'):
        git(repo, 'worktree', 'add', str(tree), branch)
        base = git(repo, 'merge-base', 'HEAD', branch)
    else:
        git(repo, 'worktree', 'add', '-b', branch, str(tree), 'HEAD')
        base = git(tree, 'rev-parse', 'HEAD')
    meta = Path(tree.joinpath('.git').read_text().split('gitdir:', 1)[1].strip())
    meta.joinpath('varic-base').write_text(base)
    meta.joinpath('locked').write_text(LOCKED)  # no prune or gc drops it, wherever git runs
    where = host.replace('\\', '/')
    meta.joinpath('gitdir').write_text(f'{where}/{DIR.as_posix()}/{name}/.git\n')
    with tree.joinpath('.git').open('r+') as link:  # Windows: hidden, so no 'w'
        link.write(f'{LINK}{meta.name}\n')
        link.truncate()
    exclude = repo / '.git' / 'info' / 'exclude'
    exclude.parent.mkdir(exist_ok=True)
    if '/.varic/' not in (exclude.read_text() if exclude.exists() else ''):
        with exclude.open('a') as f:
            f.write('\n/.varic/\n')
    _hooks(repo, tree)


def _hooks(repo, tree):
    """The repo's own git hooks run on the agent's commits as on a laptop. A hook manager
    (husky) installed with a RELATIVE core.hooksPath writes its helper (`.husky/_`, gitignored)
    only into the checkout, so a worktree has the branch's hooks but not the helper they run
    through. Copy exactly those generated files in; the repo's config is never written.
    The runner's twin: runner/worktree_home.prepare."""
    rel = git(repo, 'config', '--file', str(repo / '.git' / 'config'), '--default', '',
              'core.hooksPath')  # fmt: skip
    if not rel or os.path.isabs(rel) or os.path.normpath(rel).startswith('..'):
        return
    made = git(repo, 'ls-files', '-z', '--others', '--ignored', '--exclude-standard', '--', rel)
    for name in filter(None, made.split('\0')):
        tree.joinpath(name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo / name, tree / name, follow_symlinks=False)


def leave(repo, name, host=''):
    """Remove the worktree, and its branch varic/<name>, when neither holds anything past the
    base, not even an ignored file. -> None when removed, else why it was kept. Anything
    unexpected keeps it; git never looks into a submodule, so one checked out here keeps it."""
    repo = Path(repo)
    tree = repo / DIR / name
    meta = tree / tree.joinpath('.git').read_text().removeprefix('gitdir:').strip()
    base = meta.joinpath('varic-base').read_text().strip()
    ref = f'refs/heads/varic/{name}'
    head = git(tree, 'rev-parse', '--symbolic-full-name', 'HEAD')
    if head not in (ref, 'HEAD'):  # 'HEAD': detached
        return f'it is on branch {head.removeprefix("refs/heads/")}, not varic/{name}'
    if not git(repo, 'for-each-ref', ref):
        return f'its branch varic/{name} is gone'
    users = git(repo, 'worktree', 'list', '--porcelain').splitlines().count(f'branch {ref}')
    if users > (head == ref):
        return f'its branch varic/{name} is checked out in another folder'
    if meta.joinpath('modules').exists():
        return 'it has a submodule checked out'
    # `-uall` even when the repo sets status.showUntrackedFiles=no, which would list nothing
    if git(tree, 'status', '--porcelain', '--ignored', '--untracked-files=all',
           '--ignore-submodules=all'):  # fmt: skip
        return 'it has files that are not committed'
    # a file marked assume-unchanged (lower case) or skip-worktree (S) hides its edits from status
    if any(f[:1].islower() or f[:1] == 'S' for f in git(tree, 'ls-files', '-v').splitlines()):
        return 'git is told to skip changes to some of its files'
    if any(git(tree, 'rev-list', '--count', '--end-of-options', f'{base}..{r}') != '0'
           for r in ('HEAD', ref)):  # fmt: skip
        return f'it has commits (branch varic/{name})'
    # By hand, not `git worktree remove`: git records the tree at the host's path (enter()), which
    # a git in the sandbox cannot find.
    shutil.rmtree(tree, onerror=lambda f, p, _: (os.chmod(p, 0o700), f(p)))
    _forget(repo, name, host or str(repo))
    git(repo, 'branch', '-D', f'varic/{name}')
    return None


def branches(repo, agent_id, host, *kept):
    """A deleted agent's branches whose folder is gone go when HEAD already has all of them.
    -> the names of those kept."""
    repo, left = Path(repo), []
    refs = git(repo, 'for-each-ref', '--format=%(refname:short)', f'refs/heads/varic/{agent_id}-*')
    for branch in refs.split():
        name = branch.removeprefix('varic/')
        if (repo / DIR / name).exists() or name in kept:
            continue
        try:
            git(repo, 'merge-base', '--is-ancestor', branch, 'HEAD')
            _forget(repo, name, host)
            git(repo, 'branch', '-D', branch)
        except RuntimeError:
            left.append(name)
    return left


if __name__ == '__main__':
    op, *args = sys.argv[1:]
    try:
        print(json.dumps({'ok': {'enter': enter, 'leave': leave, 'branches': branches}[op](*args)}))
    except Exception as exc:
        print(json.dumps({'error': str(exc)}))
