import json
import subprocess
import threading
import uuid
from pathlib import Path

from llm_core.runtime.scrub import sanitize_error
from setup_core import cage_argv

from . import sandbox, worktree_git
from .proc import FLAGS
from .worktree_git import DIR

_LOCK = threading.Lock()
SOURCE = Path(worktree_git.__file__).read_text(encoding='utf-8')
TIMEOUT = 120


def _box(boxed, required, note):
    if not boxed:
        return None
    rt = sandbox.runtime()
    ready = rt and sandbox.has_image(rt)
    if rt and not ready and sandbox._old_images(rt):
        note('Updating the sandbox — a one-time download of a few minutes.')
        sandbox.image(rt)
        ready = True
    if ready:
        return rt
    if required or sandbox.ON_BOX:
        raise RuntimeError('the sandbox is not ready, and git on a sandboxed repo runs only in it')
    return None


def _run(rt, op, repo, name, *more):
    if not rt:
        return getattr(worktree_git, op)(repo, name, *more)
    box = f'varic-git-{uuid.uuid4().hex[:12]}'
    argv = [rt.bin, 'run', '--rm', '-i', '--name', box, '--label', sandbox.LABEL, '--network', 'none',
            *cage_argv.hardening_args(pids=64, mem_mb=512, cpus='1', tmp_mb=64),
            '--env', 'HOME=/tmp', '--env', "GIT_CONFIG_PARAMETERS='safe.directory'='*'",
            *sandbox.bind(repo, sandbox.WORK), '--workdir', '/',
            *sandbox.user(rt), sandbox.tag(), 'python3', '-I', '-', op, sandbox.WORK, name, *more]  # fmt: skip
    try:
        done = subprocess.run(argv, input=SOURCE, capture_output=True, encoding='utf-8',
                              timeout=TIMEOUT, creationflags=FLAGS)  # fmt: skip
    except subprocess.TimeoutExpired:
        subprocess.run(
            [rt.bin, 'rm', '-f', box], capture_output=True, timeout=30, creationflags=FLAGS
        )
        raise RuntimeError(f'git in the sandbox took over {TIMEOUT} s and was stopped') from None
    try:
        out = json.loads(done.stdout)
    except ValueError:
        tail = (done.stderr or done.stdout).strip()[-300:]
        raise RuntimeError(f'git in the sandbox: {tail}') from None
    if 'error' in out:
        raise RuntimeError(out['error'])
    return out['ok']


def _quiet(message):
    pass


def enter(repo, name, *, boxed, required=True, note=_quiet, start=()):
    """The chat's worktree (made when missing), or None when `repo` is not a git repo. `boxed`:
    the agent's sandbox is on. `required`: then git never runs on the host (open_box's).
    `start`: the branches a new one forks from, the first that exists (`worktree_git.enter`)."""
    repo = Path(repo)
    if not (repo / '.git').is_dir():
        return None
    tree = repo / DIR / name
    with _LOCK:
        if not worktree_git.whole(tree):
            _run(_box(boxed, required, note), 'enter', repo, name, str(repo.resolve()), *start)
    return tree


def envs(repo, tree, *, boxed, required=True):
    """Bring the person's own env files into the chat's worktree (`worktree_git.envs`). -> the
    names copied; git runs only when a file there differs from the project folder's."""
    repo, tree = Path(repo), Path(tree)
    digest = worktree_git._digest
    if all(digest(f) in ('', digest(tree / f.name)) for f in repo.glob('.env*')):
        return []
    with _LOCK:
        return _run(_box(boxed, required, _quiet), 'envs', repo, tree.name)


def leave(repo, tree, *, boxed, required=True):
    """After a run: remove a worktree with nothing in it. -> None when removed, else why kept."""
    with _LOCK:
        repo = Path(repo)
        return _run(
            _box(boxed, required, _quiet), 'leave', repo, Path(tree).name, str(repo.resolve())
        )


def step(repo, tree, message, *, boxed, required=True):
    """Save what the chat's turn changed as one step (`worktree_git.step`)."""
    with _LOCK:
        return _run(_box(boxed, required, _quiet), 'step', Path(repo), Path(tree).name, message)


def undo(repo, tree, before, after, message, *, boxed, required=True):
    """Undo one saved step of the chat (`worktree_git.undo`)."""
    with _LOCK:
        return _run(_box(boxed, required, _quiet), 'undo', Path(repo), Path(tree).name,
                    before, after, message)  # fmt: skip


def sweep(repo, agent_id, *, boxed, required=True):
    """A deleted agent's worktrees: the empty ones go, and so does a branch whose folder is gone
    when HEAD already has all of it. -> the names of those kept, with work."""
    if not (Path(repo) / '.git').is_dir():
        return []
    kept = []
    for tree in sorted((Path(repo) / DIR).glob(f'{agent_id}-*')):
        try:
            removed = leave(repo, tree, boxed=boxed, required=required) is None
        except Exception:
            removed = False
        if not removed:
            kept.append(tree.name)
    with _LOCK:
        repo = Path(repo)
        kept += _run(_box(boxed, required, _quiet), 'branches', repo, str(agent_id),
                     str(repo.resolve()), *kept)  # fmt: skip
    return kept


def _say(sink, message):
    sink.step('status', 'worktree', {'message': message})


def use(agent, chat, sink, required=True, own_envs=False):
    """(agent working in the chat's worktree, the tree) when the chat asked for one; else
    (agent, None). Both planes call it around a turn; `required` as for the turn's sandbox.
    `own_envs`: the folder is the person's own, so its env files come along (`envs`)."""
    if not agent.get('worktree'):
        return agent, None
    try:
        tree = enter(agent['workdir'], f'{agent["id"]}-{chat}', boxed=agent.get('sandbox', True),
                     required=required, start=agent.get('start') or (),
                     note=lambda m: sink.step('status', 'sandbox', {'message': m}))  # fmt: skip
    except Exception as exc:
        _say(sink, f'No worktree ({sanitize_error(exc)}): working in the folder itself.')
        return agent, None
    if not tree:
        _say(sink, 'Not a git repository: working in the folder itself.')
        return agent, None
    _say(sink, f'Working in its own worktree: {DIR.as_posix()}/{tree.name}.')
    if own_envs:
        _bring(agent, tree, sink, required)
    return {**agent, 'workdir': str(tree), 'mount': agent['workdir']}, tree


def _bring(agent, tree, sink, required):
    """Says each env file copied by name; a copy that fails never stops the turn."""
    try:
        names = envs(agent['workdir'], tree, boxed=agent.get('sandbox', True), required=required)
    except Exception as exc:
        _say(sink, f"Could not copy the project's env files: {sanitize_error(exc)}")
        return
    if names:
        _say(sink, f'Copied from the project folder, and never committed: {", ".join(names)}.')


def tidy(agent, tree, sink, required=True, quiet=False):
    """`quiet`: a kept worktree is expected, so only its removal is said."""
    where = f'{DIR.as_posix()}/{tree.name}'
    try:
        why = leave(agent['mount'], tree, boxed=agent.get('sandbox', True), required=required)
    except Exception as exc:
        left = 'it is kept' if tree.exists() else 'its folder is gone'
        _say(sink, f'Could not tidy {where} ({left}): {sanitize_error(exc)}')
        return
    if why and quiet:
        return
    _say(sink, f'Kept {where}: {why}.' if why else 'Nothing changed: the worktree was removed.')
