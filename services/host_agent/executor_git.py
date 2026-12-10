"""A repo's own `.git/config` can name commands git runs for whoever asks it a question:

    hooks, fsmonitor             `-c core.hooksPath=/dev/null`, `-c core.fsmonitor=`
    a pager                      `--no-pager` (covers `core.pager` and every `pager.<cmd>`)
    external diff                `-c diff.external=`, and `--no-ext-diff` on each diffing op
                                 for the per-driver `diff.<x>.command`
    textconv                     `--no-textconv` on each op that can run one (`log`, `show`,
                                 `diff`, `blame` -- blame runs it BY DEFAULT, and with
                                 `cachetextconv` writes `refs/notes/textconv/*`)
    signature checks             `-c log.showSignature=false` (+ `--no-show-signature`), so
                                 `gpg.program` is never reached
    a remote helper, lazy fetch  `GIT_ALLOW_PROTOCOL` is the allow-list and beats a repo's
                                 own `protocol.ext.allow=always`; `GIT_NO_LAZY_FETCH` stops a
                                 partial clone fetching a missing object from its "promisor"
    credential helper, askpass   `-c credential.helper=`, `-c core.askPass=`, `GIT_ASKPASS`
    a file named by config       `blame.ignoreRevsFile` cannot be unset; its error is not echoed
    writes on a read             `GIT_OPTIONAL_LOCKS=0` (no index refresh)
    a repo found by walking UP   `GIT_CEILING_DIRECTORIES`: only the folder asked about
    system, user config          `GIT_CONFIG_NOSYSTEM`, `GIT_CONFIG_GLOBAL`, `GIT_ATTR_NOSYSTEM`

Smudge and clean filters run only where git reads or writes the working tree; the read ops
name a rev on both sides and never do. Aliases cannot shadow a built-in command.

`ps` shows every user on the box a process's argv, and a token in a remote URL is written into
`.git/config` by the clone itself. A `store` credential helper writes the token to disk, and
macOS's keychain helper can hang a fetch asking to.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager

#: Transports `sync` may use to reach origin. Anything else (ext::, fd::, file://) is a way
#: to run a command or read the box's disk through a remote URL.
SYNC_PROTOCOLS = ('https', 'ssh')
# backend's repo_branches.MAX_BRANCHES: host_agent cannot import the backend.
MAX_BRANCHES = 300

OUTPUT_CAP = 256 * 1024

LOG_MAX = 50

CHANGES_MAX_FILES = 300
PATCH_CAP = 400_000

_CHANGE = {'A': 'added', 'C': 'added', 'D': 'removed', 'R': 'renamed'}

_SHA = re.compile(r'^[0-9a-f]{7,40}$')
_REF = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$')

_ENV = {
    'GIT_CONFIG_NOSYSTEM': '1',
    'GIT_CONFIG_GLOBAL': '/dev/null',
    'GIT_TERMINAL_PROMPT': '0',
    'GIT_ASKPASS': '',
    'GIT_OPTIONAL_LOCKS': '0',
    'GIT_NO_REPLACE_OBJECTS': '1',
    'GIT_ATTR_NOSYSTEM': '1',
    'GIT_NO_LAZY_FETCH': '1',
}
_HARDEN = [
    arg
    for kv in (
        'core.hooksPath=/dev/null',
        'core.fsmonitor=',
        'core.pager=cat',
        'core.askPass=',
        'credential.helper=',
        'diff.external=',
        'log.showSignature=false',
        'color.ui=false',
        'protocol.allow=never',
    )
    for arg in ('-c', kv)
]


class GitError(Exception):
    def __init__(self, code: str, msg: str):
        super().__init__(msg)
        self.code = code
        self.msg = msg


def rev(value) -> str:
    value = str(value or '')
    if _SHA.match(value) or value == 'HEAD':
        return value
    if (
        _REF.match(value)
        and '..' not in value
        and '//' not in value
        and not value.endswith(('/', '.', '.lock'))
    ):
        return value
    raise GitError('invalid', f'`{value[:80]}` is not a commit sha or a branch name.')


@contextmanager
def credential(token: str):
    if not token:
        yield {}
        return
    tmp = tempfile.mkdtemp(prefix='varic-git-')
    try:
        secret = os.path.join(tmp, 'token')
        with os.fdopen(os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as fh:
            fh.write(token)
        askpass = os.path.join(tmp, 'askpass')
        with os.fdopen(os.open(askpass, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700), 'w') as fh:
            fh.write(
                '#!/bin/sh\n'
                f'case "$1" in Username*) echo x-access-token ;; *) cat \'{secret}\' ;; esac\n'
            )
        yield {'GIT_ASKPASS': askpass}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _git(root, args, timeout, *, protocols=(), auth=None):
    allow = [x for p in protocols for x in ('-c', f'protocol.{p}.allow=always')]
    env = {k: os.environ[k] for k in ('PATH', 'HOME', 'SSH_AUTH_SOCK') if k in os.environ}
    env.update(_ENV)
    env['GIT_ALLOW_PROTOCOL'] = ':'.join(protocols)
    if root is not None:
        env['GIT_CEILING_DIRECTORIES'] = os.path.dirname(os.path.realpath(root))
    env.update(auth or {})
    try:
        proc = subprocess.run(
            ['git', '--no-pager', *_HARDEN, *allow, *args],
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise GitError('timeout', f'git did not answer within {timeout:.0f}s.') from exc
    if proc.returncode != 0:
        raise GitError(
            'failed', proc.stderr.decode('utf-8', 'replace').strip()[:500] or 'git failed'
        )
    return proc.stdout


def capped(raw: bytes) -> str:
    text = raw[:OUTPUT_CAP].decode('utf-8', 'replace')
    if len(raw) > OUTPUT_CAP:
        text += (
            f'\n\n[truncated: output is {len(raw):,} bytes; only the first '
            f'{OUTPUT_CAP:,} bytes are shown]'
        )
    return text


def head(root, timeout):
    return {'sha': _git(root, ['rev-parse', 'HEAD'], timeout).decode().strip()}


def default_branch(root, timeout):

    def ask(*args) -> str:
        try:
            return _git(root, list(args), timeout).decode('utf-8', 'replace').strip()
        except GitError as exc:
            if exc.code != 'failed':
                raise
            return ''

    def safe(name: str) -> str:
        try:
            return rev(name) if name else ''
        except GitError:
            return ''

    # A folder that is not a repository has no branch to report: '' would read as a
    # detached HEAD, and setup would ask about a commit that does not exist.
    if not ask('rev-parse', '--git-dir'):
        raise GitError('notgit', 'This folder is not a git repository.')
    origin = safe(
        ask('symbolic-ref', '-q', 'refs/remotes/origin/HEAD').removeprefix('refs/remotes/origin/')
    )
    checked_out = safe(ask('symbolic-ref', '-q', 'HEAD').removeprefix('refs/heads/'))
    # Never a guessed `master`/`main`: the clone's recorded default, else what is checked out.
    # `checked_out` is what a setup in this folder runs on ('' on a detached HEAD).
    return {'branch': origin or checked_out, 'origin': origin, 'checked_out': checked_out}


def branches(root, timeout):
    """Local heads and origin's branches, by short name, each once, newest commit first and
    capped like the backend's picker; never `origin/HEAD`."""
    raw = _git(
        root,
        ['for-each-ref', '--sort=-committerdate', '--format=%(refname)', 'refs/heads/',
         'refs/remotes/origin/'],
        timeout,
    )  # fmt: skip
    names = {}
    for ref in raw.decode('utf-8', 'replace').splitlines():
        if ref != 'refs/remotes/origin/HEAD':
            names[ref.removeprefix('refs/heads/').removeprefix('refs/remotes/origin/')] = None
    return {'branches': list(names)[:MAX_BRANCHES]}


def sync(root, ref, timeout, *, auth=None):
    ref = rev(ref)
    try:
        _git(
            root,
            [
                'fetch',
                '--depth',
                '1',
                '--no-tags',
                'origin',
                f'+refs/heads/{ref}:refs/remotes/origin/{ref}',
            ],
            timeout,
            protocols=SYNC_PROTOCOLS,
            auth=auth,
        )
    except GitError as exc:
        if exc.code == 'failed' and "couldn't find remote ref" in exc.msg:
            raise GitError(
                'notfound',
                f'Branch `{ref}` does not exist on origin. Nothing was substituted for it.',
            ) from exc
        raise
    _git(root, ['checkout', '-q', '--detach', '--force', f'refs/remotes/origin/{ref}'], timeout)
    return head(root, timeout)


def log(root, path, ref, n, timeout):
    n = max(1, min(int(n or 20), LOG_MAX))
    args = [
        'log',
        f'-n{n}',
        '--no-decorate',
        '--no-show-signature',
        '--no-ext-diff',
        '--no-textconv',
        '--format=%H%x09%an%x09%aI%x09%s',
        '--end-of-options',
        rev(ref or 'HEAD'),
    ]
    return {'text': capped(_git(root, [*args, '--', *([path] if path else [])], timeout))}


def show(root, ref, path, timeout):
    args = ['show', '--no-textconv', '--no-ext-diff', '--end-of-options', f'{rev(ref)}:{path}']
    return {'text': capped(_git(root, args, timeout))}


def diff_stat(root, a, b, timeout):
    args = [
        'diff',
        '--stat',
        '--no-ext-diff',
        '--no-textconv',
        '--submodule=short',
        '--end-of-options',
        rev(a),
        rev(b),
        '--',
    ]
    return {'text': capped(_git(root, args, timeout))}


def blame(root, path, start, end, ref, timeout):
    start, end = int(start), int(end)
    if not 1 <= start <= end:
        raise GitError('invalid', f'Line range {start},{end} is not a range.')
    # No --end-of-options: blame's own parser then takes the rev as a path (git 2.50). The
    # rev is already refused if it starts with '-', which is what that flag would guard.
    # --no-textconv: blame is the one command that runs `diff.<x>.textconv` by default.
    args = [
        'blame',
        '--porcelain',
        '--no-textconv',
        f'-L{start},{end}',
        rev(ref or 'HEAD'),
        '--',
        path,
    ]
    try:
        return {'text': capped(_git(root, args, timeout))}
    except GitError as exc:
        # `blame.ignoreRevsFile` may name any file on disk, and git quotes the first line
        # of it that is not a commit id in this error. Nothing on the command line can
        # unset it (an empty value clears the list only after every file was parsed).
        if exc.code == 'failed' and 'invalid object name' in exc.msg:
            raise GitError(
                'failed',
                'git blame could not read a commit it was pointed at: the ref, or a line '
                "of this repository's blame.ignoreRevsFile.",
            ) from None
        raise


def _commit(root, name, timeout) -> str:
    name = rev(name)
    for candidate in (f'refs/heads/{name}', f'refs/remotes/origin/{name}', name):
        args = ['rev-parse', '--verify', '--quiet', '--end-of-options', candidate + '^{commit}']
        try:
            return _git(root, args, timeout).decode().strip()
        except GitError as exc:
            if exc.code != 'failed':
                raise
    return ''


def _records(raw: bytes, lead: int):
    """`git diff -z` output as `(fields, old_path, path)`. A record is `lead` tab-separated
    fields and a path; for a rename or a copy the path is two further NUL-ended records."""
    tokens = raw.decode('utf-8', 'replace').split('\0')
    i = 0
    while i < len(tokens) - 1:
        parts = tokens[i].split('\t', lead)
        i += 1
        if lead == 1 and parts[0][:1] not in ('R', 'C'):
            parts.append(tokens[i])
            i += 1
        if len(parts) > lead and parts[lead]:
            yield parts[:lead], '', parts[lead]
        elif i + 1 < len(tokens):
            yield parts[:lead], tokens[i], tokens[i + 1]
            i += 2


def changes(root, base, head, path, timeout):
    out = {'base_sha': _commit(root, base, timeout), 'head_sha': _commit(root, head, timeout)}
    if not (out['base_sha'] and out['head_sha']):
        return out
    diff = ['diff', '-M', '--no-ext-diff', '--no-textconv', '--submodule=short']
    span = ['--end-of-options', f'{out["base_sha"]}...{out["head_sha"]}', '--']
    if path:
        raw = _git(root, [*diff, '--unified=3', *span, f':(literal){path}'], timeout)
        patch = raw[:PATCH_CAP].decode('utf-8', 'replace')
        return {**out, 'patch': patch, 'truncated': len(raw) > PATCH_CAP}
    letters = {
        new: (code[0][:1], old)
        for code, old, new in _records(
            _git(root, [*diff, '--name-status', '-z', *span], timeout), 1
        )
    }
    files, additions, deletions = [], 0, 0
    counted = _records(_git(root, [*diff, '--numstat', '-z', *span], timeout), 2)
    for (adds, dels), old, new in sorted(counted, key=lambda record: record[2]):
        letter, renamed_from = letters.get(new, ('M', ''))
        binary = adds == '-'
        a, d = (0, 0) if binary else (int(adds), int(dels))
        additions, deletions = additions + a, deletions + d
        files.append(
            {
                'path': new,
                'old_path': old or renamed_from,
                'status': _CHANGE.get(letter, 'modified'),
                'additions': a,
                'deletions': d,
                'binary': binary,
            }
        )
    return {
        **out,
        'files': files[:CHANGES_MAX_FILES],
        'additions': additions,
        'deletions': deletions,
        'files_truncated': len(files) > CHANGES_MAX_FILES,
        'files_total': len(files),
    }
