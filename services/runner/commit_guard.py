"""The runner's own check of a ticket's final commit, before it can be done.

The worker is TOLD to commit through the repo's hooks and leave their config alone; live runs
showed that telling is not enough (a stub tool on PATH got a pre-commit hook past, an eslint
override got a lint rule past, a review round amended the feature away). So whenever HEAD
moved past the ticket's original base — after the worker, after the retry ladder, after the
fix/review rounds and after a conflict rebase — the net change base..HEAD is checked here:

- `drifted`: the hook setup the agent can reach (the shared core.hooksPath, the clone's
  generated helper, the shared .git/hooks, the clone's node_modules/.bin tools) is compared
  with the `snapshot` taken when the run's worktree was prepared, before any model ran.
- only generated/tooling paths left (graphify-out/, .varic/, the runner's injected files).
- `config_touched`: hook, lint, format, commit-message or secret-scan config, a committed
  node_modules, package.json hook/lint keys or scripts, or an added suppression comment —
  unless the ticket's title/description/acceptance names the file or the tool (whole word).
- `recheck`: the net tree committed again in a scratch worktree through the snapshot's hooks,
  with the runner's startup PATH first: nothing the agent changed on PATH is trusted.

Not covered (see RUNNER_SETUP): the agent runs as the same user, unsandboxed, so it can still
write to a user-writable directory already on the startup PATH.

A sibling of main (see `main._seam_module`); main is reached as `main.<name>`.
"""

import fnmatch
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys

main = sys.modules['runner.main']

STARTUP_PATH = os.environ.get('PATH', '')  # before any agent ran; nothing it does reaches it
GENERATED = ('graphify-out/', '.varic/')
CONFIG = (
    '.lintstagedrc*', 'lint-staged.config.*', 'commitlint.config.*', '.commitlintrc*',
    'eslint.config.*', '.eslintrc*', '.eslintignore', '.prettierrc*', 'prettier.config.*',
    '.prettierignore', '.pre-commit-config.yaml', 'lefthook.y*ml', 'biome.json', 'biome.jsonc',
    '.stylelintrc*', 'stylelint.config.*', 'tsconfig*.json', 'pyproject.toml', '.flake8',
    'setup.cfg', 'ruff.toml', '.ruff.toml', '.gitleaks.toml', '.gitleaksignore',
    '.secrets.baseline', '.markdownlint*', '.secretlintrc*', '.editorconfig',
)  # fmt: skip
HOOK_DIRS = ('.husky', '.githooks', '.git-hooks')
PROTECTED_DIRS = ('node_modules',)
PACKAGE_KEYS = ('lint-staged', 'husky', 'commitlint', 'eslintConfig', 'eslintIgnore', 'prettier',
                'simple-git-hooks', 'pre-commit', 'nano-staged', 'scripts')  # fmt: skip
TOOLS = ('eslint', 'prettier', 'husky', 'commitlint', 'lint-staged', 'lefthook', 'biome',
         'stylelint', 'ruff', 'flake8', 'pylint', 'mypy', 'gitleaks', 'secretlint',
         'detect-secrets', 'markdownlint', 'editorconfig', 'tsconfig', 'nano-staged',
         'simple-git-hooks', 'bandit', 'pyright')  # fmt: skip
DISABLES = {
    'eslint-disable': ('eslint',),
    'eslint ': ('eslint',),  # /* eslint <rule>: off */
    'prettier-ignore': ('prettier',),
    'noqa': ('noqa', 'ruff', 'flake8'),
    '@ts-ignore': ('ts-ignore',),
    '@ts-nocheck': ('ts-nocheck',),
    '@ts-expect-error': ('ts-expect-error',),
    'gitleaks:allow': ('gitleaks',),
    'pragma: allowlist secret': ('detect-secrets',),
    'nosec': ('nosec', 'bandit'),
    'biome-ignore': ('biome',),
    'type: ignore': ('mypy', 'pyright'),
    'pylint: disable': ('pylint',),
    'stylelint-disable': ('stylelint',),
}
ASK_FIELDS = ('title', 'what_to_do', 'raw_markdown', 'description', 'acceptance_criteria',
              'acceptance')  # fmt: skip
CONFIG_NOTE = "⚠ the AI changed the repo's lint/hook config to get past a hook: "
EMPTY_NOTE = '⚠ the commit has none of the requested change — only generated files'
RECHECK_NOTE = "⚠ the repo's {hook} hook fails on this change (the AI's commit got past it): "
TOOL_NOTE = "⚠ a tool the repo's {hook} hook needs is missing (or was faked by the AI): "
RECHECK_INFRA = "⚠ the runner's own commit of this change failed (the AI's commit got past it): "
SETUP_NOTE = "⚠ the repo's hook setup was changed during the run: "
BIN_NOTE = '⚠ a hook tool changed during the run: '
_SNAPS: dict = {}


def _git(cwd: str, *args: str) -> str:
    run = subprocess.run(['git', '-c', 'diff.renames=false', '-C', cwd, *args],
                         capture_output=True, text=True)  # fmt: skip
    return run.stdout if run.returncode == 0 else ''


def _digest(path: str) -> str:
    try:
        with open(path, 'rb') as f:
            return hashlib.sha1(f.read()).hexdigest()
    except OSError:
        return ''


def _bins(repo: str) -> dict:
    found = {}
    for sub in ('', *main._worktree_home.SUBS):
        d = os.path.join(repo, sub, 'node_modules', '.bin')
        for name in os.listdir(d) if os.path.isdir(d) else ():
            p = os.path.join(d, name)
            try:
                st, ln = os.stat(p), os.lstat(p)
            except OSError:
                continue
            found[os.path.join(sub, name)] = (st.st_size, st.st_mtime_ns, ln.st_ino, st.st_ino)
    return found


def _state(repo: str) -> dict:
    rel = _git(repo, 'config', 'core.hooksPath').strip()
    helper = _git(repo, 'ls-files', '-z', '--others', '--ignored', '--exclude-standard', '--', rel)
    hooks = os.path.join(_git(repo, 'rev-parse', '--git-common-dir').strip() or '.git', 'hooks')
    hooks = hooks if os.path.isabs(hooks) else os.path.join(repo, hooks)
    return {
        'hooks_path': rel,
        'hooks_dir': bool(rel) and os.path.isdir(os.path.join(repo, rel)),
        'helper': {f: _digest(os.path.join(repo, f)) for f in helper.split('\0') if f}
        if rel
        else {},
        'git_hooks': {
            n: _digest(os.path.join(hooks, n))
            for n in (os.listdir(hooks) if os.path.isdir(hooks) else ())
            if not n.endswith('.sample') and os.path.isfile(os.path.join(hooks, n))
        },
        'bins': _bins(repo),
    }


def snapshot(repo: str, fresh: bool = False) -> None:
    """Record the repo's hook setup at a trusted moment: the run worktree's prepare, before
    any model ran. A ticket worktree made later keeps the run's snapshot."""
    repo = os.path.realpath(repo)
    if fresh or repo not in _SNAPS:
        _SNAPS[repo] = _state(repo)


def drifted(repo: str) -> tuple:
    snap = _SNAPS.get(repo)
    if snap is None:
        return '', ''
    now = _state(repo)
    setup = [k for k in ('hooks_path', 'helper', 'git_hooks') if now[k] != snap[k]]
    if setup:
        return 'infra', SETUP_NOTE + ', '.join(setup)
    tools = sorted(n for n, v in now['bins'].items() if snap['bins'].get(n) != v)
    if tools:
        return 'infra', BIN_NOTE + ', '.join(tools)
    return '', ''


def check(ticket: dict, cwd: str, base: str) -> tuple:
    """('', '') when the ticket's net change base..HEAD may land, else (error_kind, note)."""
    head = _git(cwd, 'rev-parse', 'HEAD').strip()
    if not base or not head or head == base:
        return '', ''
    repo = os.path.realpath(main._worktree_home._repo_of(cwd))
    kind, note = drifted(repo)
    if kind:
        return kind, note
    files = [f for f in _git(cwd, 'diff', '--name-only', base, head).splitlines() if f]
    if not [f for f in files if not generated(f)]:
        return 'agent', EMPTY_NOTE
    hooks_dir = (_SNAPS.get(repo) or {}).get('hooks_path', '')
    touched = config_touched(ticket, cwd, base, head, files, hooks_dir)
    if touched:
        return 'agent', CONFIG_NOTE + ', '.join(touched)
    return recheck(cwd, base, head, repo)


def generated(path: str) -> bool:
    if path.startswith(GENERATED):
        return True
    for pat in main._RUNNER_INJECTED_PATTERNS:
        p = pat.strip('/')
        if p.startswith('node_modules'):
            continue  # a committed node_modules is a protected path, never "generated"
        if path == p or path.startswith(p + '/') or fnmatch.fnmatch(os.path.basename(path), p):
            return True
    return False


def ticket_text(ticket: dict) -> str:
    return ' '.join(str(ticket.get(k) or '') for k in ASK_FIELDS)


def _word(text: str, word: str) -> bool:
    return bool(re.search(rf'(?<![\w-]){re.escape(word)}(?![\w-])', text, re.IGNORECASE))


def _asks(text: str, *words: str) -> bool:
    """The ticket names one of `words`, whole word, any case. Only a known tool name, a file
    name or a marker counts: a language name ("TypeScript") does not ask for a suppression."""
    return any(_word(text, w) for w in words if w and (w in TOOLS or not w.isalpha()))


def hook_path(path: str, hooks_dir: str = '') -> bool:
    parts = path.split('/')
    return parts[0] in HOOK_DIRS or bool(hooks_dir) and path.startswith(hooks_dir.rstrip('/') + '/')


def protected(path: str, hooks_dir: str = '') -> bool:
    """A hook, lint, format, commit-message or secret-scan config file, at any depth."""
    name = os.path.basename(path)
    return (
        hook_path(path, hooks_dir)
        or any(p in path.split('/')[:-1] for p in PROTECTED_DIRS)
        or any(fnmatch.fnmatch(name, p) for p in CONFIG)
    )


def _asks_for(text: str, path: str, hooks_dir: str) -> bool:
    name = os.path.basename(path)
    if hook_path(path, hooks_dir):
        hookish = _word(text, 'hook') or _word(text, 'hooks')
        return (hookish and _word(text, name)) or _asks(text, 'husky', 'lefthook')
    tool = next((t for t in TOOLS if t in path.lower()), '')
    return _asks(text, name, tool)


def config_touched(ticket, cwd, base, head, files, hooks_dir='') -> list:
    """The protected config (and suppression comments) the change touches unasked."""
    text, hits = ticket_text(ticket), []
    for f in files:
        if protected(f, hooks_dir):
            if not _asks_for(text, f, hooks_dir):
                hits.append(f)
        elif os.path.basename(f) == 'package.json':
            hits += [
                f'{f} ({k})'
                for k in _package_keys(cwd, base, head, f)
                if not _asks(text, 'package.json', k)
            ]
    added = [
        line[1:]
        for line in _git(cwd, 'diff', '-U0', base, head).splitlines()
        if line.startswith('+') and not line.startswith('+++')
    ]
    for marker, tools in DISABLES.items():
        found = [line for line in added if marker in line]
        if marker == 'eslint ':
            found = [line for line in found if re.search(r'/\*\s*eslint\s+[\w/@-]+\s*:', line)]
        if found and not _asks(text, marker.strip(), *tools):
            hits.append(f'a `{marker.strip()}` comment')
    return hits


def _package_keys(cwd: str, base: str, head: str, path: str) -> list:
    def load(rev):
        try:
            return json.loads(_git(cwd, 'show', f'{rev}:{path}') or '{}')
        except ValueError:
            return {}

    old, new = load(base), load(head)
    return [k for k in PACKAGE_KEYS if old.get(k) != new.get(k)]


def clean_env(cwd: str = '') -> dict:
    """The runner's own env: its startup PATH FIRST, then the repo's .bin dirs (checked
    unchanged by `drifted`). Never a PATH the agent set."""
    bins = main._worktree_home.env({'PATH': '\0'}, cwd or os.getcwd())['PATH'].split(os.pathsep)
    path = os.pathsep.join([STARTUP_PATH, *[b for b in bins if b != '\0']])
    return {**{k: v for k, v in os.environ.items() if not k.startswith('GIT_TRACE2')}, 'PATH': path}


def recheck(cwd: str, base: str, head: str, repo: str = '') -> tuple:
    """Commit base..head's net tree again, in a scratch worktree, through the snapshot's hooks."""
    wh = main._worktree_home
    repo = repo or os.path.realpath(wh._repo_of(cwd))
    snap = _SNAPS.get(repo) or _state(repo)
    if not snap['hooks_path'] and not snap['git_hooks']:
        return '', ''
    quiet = {**os.environ, 'GIT_LFS_SKIP_SMUDGE': '1'}
    scratch = wh.path(
        f'varic-verify{os.getenv("VARIC_TAG", "")}-{os.getpid()}-{secrets.token_hex(4)}', repo
    )
    kind = ''
    try:
        add = ['git', '-c', 'core.hooksPath=/dev/null', '-C', repo, 'worktree', 'add', '-q',
               '--no-checkout', '--detach', scratch, base]  # fmt: skip
        if subprocess.run(add, capture_output=True, env=quiet).returncode:
            return 'infra', RECHECK_INFRA + 'could not make a scratch worktree'
        subprocess.run(['git', '-C', scratch, 'read-tree', '--reset', '-u', head],
                       capture_output=True, env=quiet)  # fmt: skip
        wh.prepare(scratch)  # the helper, from the clone: never the agent's worktree
        rel = snap['hooks_path']
        if rel and snap['hooks_dir'] and not os.path.isdir(os.path.join(scratch, rel)):
            return 'agent', f"⚠ the repo's hooks ({rel}) are missing from this change"
        message = _git(cwd, 'log', '-1', '--format=%B', head).strip() or 'recheck'
        args = ['-c', f'core.hooksPath={rel}'] if rel else []
        for key, fallback in (('user.email', 'runner@varic.ai'), ('user.name', 'varic-runner')):
            if not _git(scratch, 'config', key).strip():
                args += ['-c', f'{key}={fallback}']
        rc, out, events = wh.traced(
            [*args, 'commit', '-q', '-m', message], scratch, base=clean_env(scratch)
        )
        kind, hook = wh._classify(events, rc, out, scratch)
    finally:
        subprocess.run(['git', '-C', repo, 'worktree', 'remove', '--force', '--force', scratch],
                       capture_output=True)  # fmt: skip
        shutil.rmtree(scratch, ignore_errors=True)
    if not kind:
        return '', ''
    if not hook:
        return kind, RECHECK_INFRA + wh.tail(out)
    return kind, (TOOL_NOTE if kind == 'infra' else RECHECK_NOTE).format(hook=hook) + wh.tail(out)


def apply(result, ticket: dict, cwd: str, base: str):
    """`result`, or a BLOCKED WorkerResult when the change past `base` (the ticket's ORIGINAL
    base, whatever the status — a 'nothing to change' over a refused commit included) may not
    land."""
    if result is None or result.status == 'BLOCKED':
        return result
    kind, note = check(ticket, cwd, base)
    if not kind:
        return result
    print(f'[varic-runner] Ticket {ticket.get("id")}: {note}', flush=True)
    return main.WorkerResult(ticket=ticket, status='BLOCKED', files=[], notes=note,
                             metrics=result.metrics, error_kind=kind, error_message=note)  # fmt: skip


def final(result, ticket: dict, cwd: str, base: str, checked: str):
    """After the fix/review rounds: check again if they moved HEAD, and say what the final
    change is, so a done note never claims what a round amended away."""
    head = _git(cwd, 'rev-parse', 'HEAD').strip()
    if head == checked:
        return result
    blocked = apply(result, ticket, cwd, base)
    if blocked is not result:
        return blocked
    files = [f for f in _git(cwd, 'diff', '--name-only', base, head).splitlines() if f]
    result.files = files
    result.notes = '; '.join(n for n in (result.notes, 'final change: ' + ', '.join(files)) if n)
    return result


def take_back(cwd: str, base: str) -> str:
    """Reset a blocked ticket's tree to its original HEAD, so a refused commit never stays on
    a branch that can ship (in a single-ticket job the run's own branch). -> the note's tail."""
    head = _git(cwd, 'rev-parse', 'HEAD').strip() if cwd and base else ''
    if not head or head == base:
        return ''
    subprocess.run(['git', '-C', cwd, 'reset', '-q', '--hard', base], capture_output=True)
    return f' (its commit {head[:8]} was taken off the branch)'


def after_rebase(ticket: dict, cwd: str, onto: str) -> str:
    """Why a conflict rebase's result may not land ('' when it may): checked like any change."""
    base = _git(cwd, 'merge-base', onto, 'HEAD').strip()
    return check(ticket, cwd, base)[1].removeprefix('⚠ ')


def repo_neutral(persona: str) -> str:
    """A persona with the sections that only make sense in Varic's own repo (its code graph,
    its requirement registry) removed: runs happen in the person's repo."""
    own = re.compile(r'graphify|gate_audit|GATE_GAPS')
    parts = re.split(r'(?m)^(?=## )', persona)
    return ''.join(p for p in parts if not own.search(p))
