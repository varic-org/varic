import hashlib
import json
import os
import re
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
WHO = ('-c', 'user.name=Varic', '-c', 'user.email=varic@localhost')
# A saved step carries its patches, so reading one never needs the repo: per file, and in all.
FILE_CAP, TOTAL_CAP = 60_000, 400_000
DIRTY = 'The worktree has changes that are not saved in a step yet.'
CONFLICT = 'Later steps changed the same lines. Revert those steps first.'
GONE = 'Nothing of that step is left in the files to undo.'


def git(cwd, *args):
    done = subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, encoding='utf-8',
                          errors='replace', env={**os.environ, **ENV}, stdin=subprocess.DEVNULL, timeout=120,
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


def _meta(tree):
    return tree / tree.joinpath('.git').read_text().removeprefix('gitdir:').strip()


def _start(repo, names):
    """Where a new chat forks from: the first of the branches `names` that exists, here or on
    origin (origin's when the one here is only behind it), else HEAD."""
    for name in names:
        here, there = f'refs/heads/{name}', f'refs/remotes/origin/{name}'
        found = [r for r in (here, there) if git(repo, 'for-each-ref', r)]
        if len(found) == 2:
            try:
                git(repo, 'merge-base', '--is-ancestor', here, there)
                return there
            except RuntimeError:
                return here
        if found:
            return found[0]
    return 'HEAD'


def enter(repo, name, host, *start):
    """Make the chat's worktree: a new branch from the first of the branches `start` that
    exists (HEAD with none), or carry on from its kept branch.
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
        git(repo, 'worktree', 'add', '-b', branch, str(tree), _start(repo, start))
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


#: The person's own env files, at the top of the project only.
ENV_FILE = re.compile(r'\.env(\.[\w-]+)*')
ENV_FILES = (':(glob).env', ':(glob).env.*')


def _digest(path):
    if path.is_symlink() or not path.is_file():
        return ''
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copied(tree):
    """The env files Varic copied into the chat's worktree: {name: digest of the copy}."""
    try:
        return json.loads(_meta(tree).joinpath('varic-env').read_text())
    except (OSError, ValueError):
        return {}


def envs(repo, name):
    """Copy the env files the person's git ignores (`.env`, `.env.local`) into the chat's
    worktree, so its app starts as it does in the project folder. A file the branch has, or one
    the chat made or changed, is left alone. -> the names copied now."""
    repo = Path(repo)
    tree = repo / DIR / name
    found = git(repo, 'ls-files', '-z', '--others', '--ignored', '--exclude-standard', '--',
                *ENV_FILES).split('\0')  # fmt: skip
    tracked = git(tree, 'ls-files', '-z', '--', *ENV_FILES).split('\0')
    had, new = _copied(tree), []
    for file in found:
        if not ENV_FILE.fullmatch(file) or file in tracked:
            continue
        theirs, there = _digest(repo / file), os.path.lexists(tree / file)
        ours = there and _digest(tree / file)
        if not theirs or ours == theirs or (there and ours != had.get(file)):
            continue
        # Recorded first: a copy is never in the worktree without being known as one.
        _meta(tree).joinpath('varic-env').write_text(json.dumps(had | {file: theirs}))
        had[file] = theirs
        shutil.copy2(repo / file, tree / file, follow_symlinks=False)
        new.append(file)
    return new


def _keep_out(tree, before):
    """No copied env file is saved: not one added by force, nor one in a commit the chat made
    since `before` (those commits become part of the step, without it)."""
    names = list(_copied(tree))
    if not names:
        return
    if git(tree, 'log', '--full-history', '--format=%H', f'{before}..HEAD', '--', *names):
        git(tree, 'reset', '--quiet', '--soft', git(tree, 'merge-base', before, 'HEAD'))
    git(tree, 'rm', '--quiet', '--cached', '--force', '--ignore-unmatch', '--', *names)


def leaked(tree):
    """The copied env files that are in the chat's commits, which are then not to be pushed."""
    tree = Path(tree)
    names = _copied(tree)
    base = names and _meta(tree).joinpath('varic-base').read_text().strip()
    return [n for n in names
            if git(tree, 'log', '--full-history', '--format=%H', f'{base}..HEAD', '--', n)]  # fmt: skip


def leave(repo, name, host=''):
    """Remove the worktree, and its branch varic/<name>, when neither holds anything past the
    base, not even an ignored file. -> None when removed, else why it was kept. Anything
    unexpected keeps it; git never looks into a submodule, so one checked out here keeps it."""
    repo = Path(repo)
    tree = repo / DIR / name
    meta = _meta(tree)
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
    left = git(tree, 'status', '--porcelain', '--ignored', '--untracked-files=all',
               '--ignore-submodules=all').splitlines()  # fmt: skip
    ours = {f'{s} {n}' for n, d in _copied(tree).items() if _digest(tree / n) == d
            for s in ('!!', '??')}  # fmt: skip
    if set(left) - ours:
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


def changed(tree, before, after):
    """What `before`..`after` changed: {before, after, files, additions, deletions}. A file has
    its patch, or `cut` and none when it is over FILE_CAP or the patches pass TOTAL_CAP."""
    diff = ('diff', '--no-renames', '--no-ext-diff', '--no-color')
    rows = [r for r in git(tree, *diff, '--numstat', '-z', before, after).split('\0') if r]
    parts = ('\n' + git(tree, *diff, before, after)).split('\ndiff --git ')[1:]
    files, left = [], TOTAL_CAP
    for i, row in enumerate(rows):
        added, removed, path = row.split('\t', 2)
        patch = ('diff --git ' + parts[i]).replace('\0', '') if len(parts) == len(rows) else ''
        cut = not patch or len(patch) > min(FILE_CAP, left)
        left -= 0 if cut else len(patch)
        binary = added == '-'
        files.append({'path': path, 'binary': binary, 'additions': 0 if binary else int(added),
                      'deletions': 0 if binary else int(removed),
                      'patch': '' if cut else patch, 'cut': cut})  # fmt: skip
    return {'before': before, 'after': after, 'files': files,
            'additions': sum(f['additions'] for f in files),
            'deletions': sum(f['deletions'] for f in files)}  # fmt: skip


def _saved(tree, before):
    """The step `before`..HEAD, and under `all` everything the chat changed since its base; {}
    when HEAD did not move. The next step starts where this one ended."""
    after = git(tree, 'rev-parse', 'HEAD')
    if after == before:
        return {}
    meta = _meta(tree)
    meta.joinpath('varic-step').write_text(after)
    base = meta.joinpath('varic-base').read_text().strip()
    return {**changed(tree, before, after), 'all': changed(tree, base, after)}


#: What running and checking code leaves behind, in any project: never somebody's work. A
#: project that tracks one of these keeps it; git leaves out only what is not tracked.
JUNK = ('__pycache__/', '*.py[cod]', '.pytest_cache/', '.mypy_cache/', '.ruff_cache/',
        'node_modules/', '.venv/', '.DS_Store')  # fmt: skip


def _left_out(tree):
    """git options that leave out of every step what is never the chat's work: what tools leave
    behind (`JUNK`), the env files copied in (`envs`), a link the chat made to something outside its worktree (the project's
    installed dependencies), and what the person's own git ignores everywhere. Kept with this
    chat's git data, so it holds for this chat alone."""
    root, meta = tree.resolve(), _meta(tree)
    try:
        own = Path(git(tree, 'config', '--path', '--get', 'core.excludesFile'))
    except RuntimeError:
        own = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'git' / 'ignore'
    lines = own.read_text(errors='replace').splitlines() if own.is_file() else []
    file = meta / 'varic-exclude'
    file.write_text('\n'.join([*lines, *JUNK, *(f'/{n}' for n in _copied(tree))]) + '\n')
    out = ('-c', f'core.excludesFile={file}')
    names = git(tree, *out, 'ls-files', '-z', '--others', '--exclude-standard').split('\0')
    links = []
    for name in filter(None, names):
        aim = (tree / name).resolve() if (tree / name).is_symlink() else root
        if aim != root and root not in aim.parents:
            links.append(f'/{name}')
    if links:
        with file.open('a') as f:
            f.write('\n'.join(links) + '\n')
    return out


def _inner(tree, out):
    """A repository made inside the chat's worktree would be saved as a pointer to it, without
    its files, or not at all while it has no commit. Its own history is set aside with the
    chat's git data, and its files are saved like any others."""
    names = git(tree, *out, 'ls-files', '-z', '--others', '--exclude-standard').split('\0')
    for path in (n for n in names if n.endswith('/')):
        inner = tree / path / '.git'
        if not inner.exists() or inner.is_symlink():
            continue
        kept = _meta(tree) / 'varic-inner'
        kept.mkdir(exist_ok=True)
        shutil.move(str(inner), str(kept / str(len(list(kept.iterdir())))))


def step(repo, name, message):
    """Commit whatever the chat's turn left, as one saved step. -> `_saved`'s."""
    tree = Path(repo) / DIR / name
    out = _left_out(tree)
    meta = _meta(tree)
    last = meta / 'varic-step'
    before = (last if last.exists() else meta / 'varic-base').read_text().strip()
    _inner(tree, out)
    git(tree, *out, 'add', '-A')
    _keep_out(tree, before)
    ours = [f':(exclude){n}' for n in _copied(tree)]
    if git(tree, *out, 'status', '--porcelain', *(['--', '.', *ours] if ours else [])):
        git(tree, *WHO, 'commit', '--quiet', '--no-verify', '-m', message[:200] or 'Varic step')
    return _saved(tree, before)


def undo(repo, name, before, after, message):
    """Undo the step `before`..`after` with a new commit. -> `_saved`'s for it, or {refused}:
    a later step that built on the same lines makes git refuse, and nothing is left half-undone."""
    tree = Path(repo) / DIR / name
    out = _left_out(tree)
    if git(tree, *out, 'status', '--porcelain'):
        return {'refused': DIRTY}
    start = git(tree, 'rev-parse', 'HEAD')
    try:
        git(tree, *WHO, 'revert', '--no-commit', f'{before}..{after}')
    except RuntimeError:
        _back(tree, start)
        return {'refused': CONFLICT}
    if not git(tree, 'status', '--porcelain', '--untracked-files=no'):
        _back(tree, start)
        return {'refused': GONE}
    git(tree, *WHO, 'commit', '--quiet', '--no-verify', '-m', message[:200])
    return _saved(tree, start)


def _back(tree, start):
    try:
        git(tree, 'revert', '--abort')
    except RuntimeError:
        git(tree, 'reset', '--hard', start)


OPS = {
    'enter': enter,
    'envs': envs,
    'leave': leave,
    'branches': branches,
    'step': step,
    'undo': undo,
}

if __name__ == '__main__':
    op, *args = sys.argv[1:]
    try:
        print(json.dumps({'ok': OPS[op](*args)}))
    except Exception as exc:
        print(json.dumps({'error': str(exc)}))
