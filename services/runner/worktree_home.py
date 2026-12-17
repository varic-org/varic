"""Where the runner's worktrees live, and the commit that runs the repo's own git hooks.

A commit the AI makes — or the runner makes for it — runs the repo's hooks exactly as on a
developer's laptop, never with --no-verify, and never by rewriting the repo's git config:

- The worktrees live in /tmp, under one home per repo. The home holds `node_modules`, a link
  to the repo's: node, npx and a config's imports walk up to it, and its `.bin` goes on PATH
  for the bare tool names hooks call. An agent's own `npm install` makes a node_modules of
  its own in its worktree; the shared one is never written.
- A hook manager (husky) installs into the repo with a RELATIVE core.hooksPath and writes a
  gitignored helper (`.husky/_`) only in the clone it ran in. Each new worktree gets a copy of
  exactly those generated files, so the BRANCH's own hooks run. Declared but never installed
  (the warm-up failed): a loud log, and the commit goes on — as it would on that laptop.
- A failed commit is classified from git's trace2 events, never from its wording: a hook that
  failed is the hook's verdict on the AI's change ('agent'); git failing with no hook failed
  (a lock, no identity, a full disk), a hook that cannot run (126/127) or no evidence at all is
  'infra'. A commit-msg hook refusing the runner's `KEY subject` retries once with the AI's
  own message and a `Refs: KEY` trailer.

A sibling of main (see `main._seam_module`); main is reached as `main.<name>`.
"""

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading

main = sys.modules['runner.main']

HOOK_RULE = (
    "Never use --no-verify or skip git hooks, and never edit or disable the repo's hook, lint, "
    'format or commit-message configuration (.husky/*, lint-staged, commitlint, eslint/prettier '
    'configs, a disable comment added only to get past a hook) to get a commit through. If a '
    'hook fails, fix what it reports in the code and commit again; if the rule itself blocks '
    'the requested change, stop and report BLOCKED with the reason.'
)
TAIL = 1200
TIMEOUT = 900
CANNOT_RUN = (126, 127)  # the shell's "not executable" / "command not found"
SUBS = (
    'frontend',
)  # the sub-packages the warm-up installs beside the root (main._ensure_clone_deps)


def _out(cwd: str, *args: str) -> str:
    run = subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True)
    return run.stdout.strip() if run.returncode == 0 else ''


def home(repo: str = '') -> str:
    repo = os.path.realpath(repo or os.getcwd())
    digest = hashlib.sha1(repo.encode()).hexdigest()[:8]
    return f'/tmp/varic-worktrees{os.getenv("VARIC_TAG", "")}-{digest}'


def path(name: str, repo: str = '') -> str:
    """`<home>/<name>` for a worktree of `repo` (default: the cwd, the repo `_git` acts on)."""
    repo = os.path.realpath(repo or os.getcwd())
    where = home(repo)
    os.makedirs(where, exist_ok=True)
    shared, link = os.path.join(repo, 'node_modules'), os.path.join(where, 'node_modules')
    if not os.path.isdir(shared) or os.path.realpath(link) == os.path.realpath(shared):
        return os.path.join(where, name)
    if os.path.isdir(link) and not os.path.islink(link):
        print(f'[varic-runner] WARNING: {link} is a directory, not the link to {shared} — '
              f"left as it is; the repo's tools resolve from it.", flush=True)  # fmt: skip
        return os.path.join(where, name)
    spare = f'{link}.{os.getpid()}.{threading.get_ident()}.{secrets.token_hex(4)}'
    os.symlink(shared, spare)
    try:
        os.replace(spare, link)  # atomic: a concurrent cell sees the old link or the new
    except OSError:
        os.remove(spare)  # a directory appeared there meanwhile: as above
    return os.path.join(where, name)


def prepare(worktree: str, fresh: bool = False) -> None:
    """Lock a new worktree (see `unlock_dead`) and copy the repo's generated, gitignored hook
    helper into it. The Agents tab's twin: agents_core/worktree_git._hooks."""
    reason = f'varic tag={os.getenv("VARIC_TAG", "")} pid={os.getpid()}'
    main._commit_guard.snapshot(_repo_of(worktree), fresh)  # before any model runs here
    subprocess.run(['git', '-C', worktree, 'worktree', 'lock', '--reason', reason, worktree],
                   capture_output=True)  # fmt: skip
    rel = _out(worktree, 'config', 'core.hooksPath')
    if not rel or os.path.isabs(rel) or os.path.normpath(rel).startswith('..'):
        return  # none: .git/hooks managers already run in every worktree
    repo = _repo_of(worktree)
    listed = _out(repo, 'ls-files', '-z', '--others', '--ignored', '--exclude-standard', '--', rel)
    files = [f for f in listed.split('\0') if f]
    if not files and not _out(repo, 'ls-files', '--', rel):  # a tracked hooks dir needs nothing
        print(
            f'[varic-runner] WARNING: core.hooksPath is {rel}, but its hook manager is not '
            f'installed in {repo} (did the dependency install fail?) — commits run without '
            f'those hooks, as on a laptop that never ran its install.',
            flush=True,
        )
    for f in files:
        os.makedirs(os.path.dirname(os.path.join(worktree, f)), exist_ok=True)
        shutil.copy2(os.path.join(repo, f), os.path.join(worktree, f), follow_symlinks=False)


_LOCK = re.compile(r'varic tag=(\S*) pid=(\d+)')


def unlock_dead(repo: str = '') -> None:
    """Runner worktrees are locked, so another unit's `git worktree prune` on a shared clone
    never deregisters them: under PrivateTmp every other unit's /tmp worktree looks gone. One
    whose directory is gone here AND whose runner is dead — or whose tag is this runner's
    own (its /tmp is ours to see) — is unlocked, for the prune that follows."""
    listed = _out(repo or os.getcwd(), 'worktree', 'list', '--porcelain')
    for entry in listed.split('\n\n'):
        where = entry.split('\n', 1)[0].removeprefix('worktree ')
        lock = _LOCK.search(entry)
        if not lock or os.path.exists(where):
            continue
        tag, pid = lock.group(1), int(lock.group(2))
        if tag == os.getenv('VARIC_TAG', '') or not _alive(pid):
            subprocess.run(['git', '-C', repo or os.getcwd(), 'worktree', 'unlock', where],
                           capture_output=True)  # fmt: skip


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _repo_of(worktree: str) -> str:
    """The main working tree a worktree (or that tree itself) belongs to: its common .git's
    parent."""
    common = _out(worktree, 'rev-parse', '--git-common-dir')
    if not common:
        return os.path.realpath(worktree)
    return os.path.dirname(os.path.normpath(os.path.join(worktree, common)))


def env(base: dict | None = None, worktree: str = '') -> dict:
    """`base` with the bare tools the repo's hooks call first on PATH: the home's
    node_modules/.bin, then each installed sub-package's in the clone. `worktree`: any tree of
    the repo (default: the cwd)."""
    base = dict(base or {})
    repo = _repo_of(worktree or os.getcwd())
    bins = [os.path.join(home(repo), 'node_modules', '.bin')]
    bins += [b for s in SUBS if os.path.isdir(b := os.path.join(repo, s, 'node_modules', '.bin'))]
    base['PATH'] = os.pathsep.join([*bins, base.get('PATH') or os.environ.get('PATH', '')])
    return base


def traced(args: list, cwd: str, timeout: int = TIMEOUT, base: dict | None = None) -> tuple:
    """(returncode or None on timeout, stdout+stderr in order, git's top-level trace2 events)."""
    fd, trace = tempfile.mkstemp(prefix='varic-trace2-')
    os.close(fd)
    try:
        try:
            run = subprocess.run(
                ['git', '-C', cwd, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, timeout=timeout,
                env={**_untraced(env(os.environ, cwd) if base is None else base), 'GIT_TRACE2_EVENT': trace},
            )  # fmt: skip
            rc, out = run.returncode, run.stdout
        except subprocess.TimeoutExpired as exc:
            rc, out = None, exc.output or ''
            out = out.decode(errors='replace') if isinstance(out, bytes) else out
        with open(trace, errors='replace') as f:
            events = [e for e in map(_event, f) if e and '/' not in e.get('sid', '/')]
    finally:
        os.remove(trace)
    return rc, out, events


def _untraced(base: dict) -> dict:
    """Without an inherited GIT_TRACE2_* (a runner started under git): its PARENT_SID would
    nest every top-level sid, and the filter would see no evidence."""
    return {k: v for k, v in base.items() if not k.startswith('GIT_TRACE2')}


def _event(line: str) -> dict:
    try:
        return json.loads(line)
    except ValueError:
        return {}


def _classify(events: list, rc, out: str, cwd: str = '') -> tuple:
    """(kind, failed hook's name) for a git commit/merge: ('', '') when it succeeded."""
    if rc == 0:
        return '', ''
    hooks = {
        e.get('child_id'): e.get('hook_name', '')
        for e in events
        if e.get('event') == 'child_start' and e.get('child_class') == 'hook'
    }
    failed = [
        (hooks[e['child_id']], e.get('code'))
        for e in events
        if e.get('event') == 'child_exit' and e.get('child_id') in hooks and e.get('code')
    ]
    if rc is None or not failed:
        return 'infra', ''  # a timeout, git's own refusal, or no evidence a hook said no
    hook, code = failed[-1]
    rel = _out(cwd, 'config', 'core.hooksPath') if cwd else ''
    helper_gone = bool(rel) and rel in out and ('cannot open' in out or 'No such file' in out)
    return ('infra' if code in CANNOT_RUN or helper_gone else 'agent'), hook


def tail(text: str) -> str:
    """The end of a failed command's output — where a hook or git says what went wrong."""
    return main._redact_secrets(text or '').strip()[-TAIL:]


def commit(cwd: str, messages: list, key: str = '') -> tuple:
    """Commit everything, running the repo's hooks. -> (new HEAD, kind, hook, output tail);
    HEAD is '' on failure. `messages`: the runner's, then the AI's — tried only when the
    commit-msg hook alone refused the first."""
    add = subprocess.run(['git', '-C', cwd, 'add', '-A'], capture_output=True, text=True)
    if add.returncode:
        return '', 'infra', '', tail(add.stderr)
    # Fill ONLY a missing identity: `git commit` refuses outright without one (a fresh
    # desktop clone, a CI runner). A configured user still authors their own commit.
    idents = []
    for key_, fallback in (('user.email', 'runner@varic.ai'), ('user.name', 'varic-runner')):
        if not _out(cwd, 'config', key_):
            idents += ['-c', f'{key_}={fallback}']
    kind, hook, out = 'infra', '', ''
    for n, message in enumerate(m for m in messages if m):
        has_key = key and re.search(rf'(?<![\w-]){re.escape(key)}(?![\w])', message)
        trailer = ['--trailer', f'Refs: {key}'] if n and key and not has_key else []
        rc, out, events = traced([*idents, 'commit', '-m', message, *trailer], cwd)
        kind, hook = _classify(events, rc, out, cwd)
        if not kind:
            return _out(cwd, 'rev-parse', 'HEAD'), '', '', ''
        if kind != 'agent' or hook != 'commit-msg':
            break
    return '', kind, hook, tail(out)


def merge(cwd: str, branch: str) -> tuple:
    """Merge `branch` into the worktree at `cwd`. -> (merged, why a hook refused it); a
    conflict or any other failure is (False, ''), for the caller's conflict path. A
    commit-msg refusal of git's own `Merge branch …` retries with the branch's subject."""
    rc, out, events = traced(['merge', branch, '--no-edit'], cwd)
    kind, hook = _classify(events, rc, out, cwd)
    if not kind:
        return True, ''
    subprocess.run(['git', '-C', cwd, 'merge', '--abort'], capture_output=True)
    if kind != 'agent':
        return False, ''
    if hook == 'commit-msg':
        subject = _out(cwd, 'log', '-1', '--format=%s', branch)
        rc, out, events = traced(['merge', branch, '-m', subject], cwd)
        if not _classify(events, rc, out, cwd)[0]:
            return True, ''
        subprocess.run(['git', '-C', cwd, 'merge', '--abort'], capture_output=True)
    return False, f"the repo's {hook} hook rejected the merge: {tail(out)}"
