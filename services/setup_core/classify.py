"""The safety classifier: deterministic, over parsed argv, DEFAULT ASK -- and per plane.

Read this first, and put it in the UI copy: **this is a speed bump against accidents, not a
boundary against a hostile repo.** It is not a sandbox and must never be called one. A repo
that wants to hurt you has `make`, `npm run` and a lockfile install script, and all three are
arbitrary code by design.

What it is for: a person should be asked about the step that drops their database, and not
about `node --version`. Which steps those are depends on WHAT CAN BE HURT:

* **`sudo` and friends are STOP everywhere, never ASK.** We print the command instead.
* **A throwaway cage (`disposable=True`) runs everything else**, because it is deleted when
  setup ends and has nothing to protect -- except an argument pointing at the network it sits
  on (a private address, link-local), which is asked (`netguard`). The cloud metadata service
  is STOP there: nothing a setup needs lives at the VM's credentials endpoint. A cage with NO
  egress guard around it (`guarded=False`: podman, a box not upgraded, a guard that failed)
  also asks before a network client or a program handed over as a string, as a laptop does.
* **A wrapper is judged by what it wraps.** `env`, `nice`, `timeout`, `xargs`, `find -exec`
  and friends (`WRAPPERS`) run the command after them, so `env sudo id` is sudo.
* **A laptop asks about what outlives the run**: machine installs, containers and host ports,
  destroying data, git writes (the worktree shares the person's `.git`), code handed over as a
  string, anything with stdin, and anything reaching outside the project folder. Commands are
  never shelled, so punctuation alone is no longer a question unless a shell will read it.

Tables live in `classify_rules.py`.
"""

from __future__ import annotations

import os

from setup_core import netguard
from setup_core.classify_rules import (
    ALWAYS_GLOBAL,
    CONTAINER_RUNTIMES,
    DATA_PATH,
    DATA_RESET,
    DB_DESTRUCTIVE,
    DEP_CHANGE,
    DEP_VALUED_FLAGS,
    DESTRUCTIVE_SQL,
    DESTRUCTIVE_TOKENS,
    GIT_WRITE,
    GLOBAL_FLAGS,
    LOCAL_DB_CLIENTS,
    LOCKED_INSTALL,
    MACHINE_INSTALL,
    NETWORK_CLIENTS,
    PRIVILEGE,
    RUN_EXACT,
    SHELL_META,
    SHELLISH,
    STATEFUL_CLIENTS,
    VERSION_FLAGS,
    inline_code,
    machines_own,
    sets_time,
    stops_process,
)
from setup_core.classify_runtime import runtime_install
from setup_core.classify_wrap import _program, nested, steered, unwrap  # noqa: F401
from setup_core.dbdetect import is_local_db
from setup_core.project_scripts import body as script_body
from setup_core.vocab import ASK, CLASSIFIER_VERSION, RUN, STOP

#: Where a laptop keeps temporary files: what a probe's `-o /tmp/x` means.
_TEMP = ('/tmp/', '/private/tmp/', '/var/folders/', '/private/var/folders/')


def _subcommand(argv: list) -> str | None:
    for a in argv[1:]:
        a = str(a)
        if not a.startswith('-'):
            return a
    return None


def _reaches_outside(token: str, repo_root: str) -> bool:
    """True when an argument names something outside the project folder.

    This is the boundary that replaced "ask about anything unfamiliar". A step may do what it
    likes inside the repo it was pointed at — that is what setting a project up IS — but the
    moment an argument names a home directory, an absolute path elsewhere, or a remote host,
    a human decides.
    """
    t = str(token)
    # The bit bucket is not "somewhere else": writing to it changes nothing anywhere. Found
    # live on 2026-09-19, where `curl -o /dev/null -w '%{http_code}'` -- the ordinary way to
    # ask a server for its status code -- was refused as reaching outside the project.
    if t in ('/dev/null', '/dev/stdout', '/dev/stderr'):
        return False
    if t.startswith(('http://', 'https://')):
        host = t.split('//', 1)[1].split('/', 1)[0].split(':')[0]
        return host not in ('localhost', '127.0.0.1', '0.0.0.0', '[::1]')
    if t.startswith(('ssh://', 'git@', 'ftp://', 'file://')):
        return True
    if t.startswith('~'):
        return True
    if not (t.startswith(('/', './', '../')) or os.sep in t.lstrip('-')):
        return False
    if not repo_root:
        # Nothing to judge against: an absolute path is a question, a relative one is not.
        return t.startswith('/')
    root = os.path.abspath(repo_root)
    target = os.path.abspath(os.path.join(root, t))
    return target != root and not target.startswith(root + os.sep)


def is_destructive(argv: list, stdin: str = '') -> bool:
    """Derived from argv, never declared. A model cannot make a step safe by forgetting."""
    tokens = [str(a).lower() for a in (argv or [])]
    program = _program(argv)
    if program in ('dropdb', 'rm', 'rmdir'):
        return True
    if any(t in DESTRUCTIVE_TOKENS for t in tokens):
        return True
    if program in ('docker', 'podman', 'docker-compose') and (
        # `-v` deletes volumes on `down`/`rm`; on `run` it only mounts one.
        (('-v' in tokens or '--volumes' in tokens) and ('down' in tokens or 'rm' in tokens))
        or ('volume' in tokens and ('rm' in tokens or 'remove' in tokens))
    ):
        return True
    raw = [str(a) for a in argv or []]
    if program in ('shred', 'truncate') or (
        program == 'dd' and any(t.startswith('of=') for t in raw)
    ):
        return True
    if program == 'find' and (
        '-delete' in raw
        or any(
            raw[i + 1 : i + 2] in (['rm'], ['shred'])
            for i, t in enumerate(raw)
            if t in ('-exec', '-execdir')
        )
    ):
        return True
    if program in ('chmod', 'chown') and ('-R' in raw or '--recursive' in raw):
        if any(DATA_PATH.match(t) for t in raw[1:] if not t.startswith('-')):
            return True
    if program == 'mv' and any(DATA_PATH.match(t) for t in raw[1:-1] if not t.startswith('-')):
        return True
    if DATA_RESET.search(' '.join(raw)):
        return True
    blob = ' '.join(tokens) + ' ' + (stdin or '')
    return bool(DESTRUCTIVE_SQL.search(blob))


def dependency_change(argv: list) -> str:
    """The manifest `argv` would edit when it changes the project's declared dependencies
    (`npm install x`, `pnpm add x`, `poetry add x`), else ''. A global install is the
    machine's business, not the project's, and is judged as one."""
    tokens = [str(a) for a in argv or []]
    program = _program(tokens)
    if program not in DEP_CHANGE or any(t in GLOBAL_FLAGS for t in tokens[1:]):
        return ''
    manifest, always, with_package = DEP_CHANGE[program]
    positional, i = [], 1
    while i < len(tokens):
        t = tokens[i]
        if t.startswith('-'):
            i += 2 if t in DEP_VALUED_FLAGS else 1
            continue
        positional.append(t)
        i += 1
    if not positional:
        return ''
    verb, packages = positional[0], positional[1:]
    return manifest if verb in always or (verb in with_package and packages) else ''


_RANK = {RUN: 0, ASK: 1, STOP: 2}


def _in_cage(tokens: list, guarded: bool) -> tuple[str, str]:
    """Everything runs in a disposable sandbox, except reaching into the network around it --
    and the provider's credentials service, which is never reached at all. Without an egress
    guard, a network client or inline code is asked about too."""
    for t in tokens[1:]:
        _, _, glued = t.partition('=') if t.startswith('-') else ('', '', t)
        host, kind = netguard.reaches_internal(glued, lookup=True)
        if kind == 'metadata':
            return STOP, (
                f"this reaches {host}, the cloud provider's credentials service. Setup "
                'never runs that'
            )
        if kind:
            return ASK, (
                f'this reaches {host}, a {kind} address on the network the sandbox runs in. '
                "On a cloud machine that can hold the provider's credentials."
            )
    program = _program(tokens)
    if not guarded and (program in NETWORK_CLIENTS or inline_code(program, tokens[1:])):
        return ASK, (
            f'this worker has no egress guard around the sandbox, so `{program}` could reach the '
            "worker's own network -- on a cloud machine, the provider's credentials"
        )
    return RUN, 'this sandbox is thrown away when setup finishes, so it runs'


#: `git remote` subcommands that only read.
_REMOTE_READS = frozenset({'-v', '--verbose', 'show', 'get-url'})


def _git_reads(tokens: list) -> bool:
    """`git remote`, `git remote -v`, `git remote get-url origin`: they list, they write nothing."""
    rest = tokens[2:] if len(tokens) > 1 else []
    return tokens[1:2] == ['remote'] and (not rest or rest[0] in _REMOTE_READS)


def _git_branch_writes(tokens: list) -> bool:
    """`git branch` lists; with a name, or -d/-D/-m/-c, it creates, deletes or renames one."""
    return any(not t.startswith('-') or t.lstrip('-')[:1] in 'dDmMcCf' for t in tokens[2:])


def classify(
    argv: list,
    stdin: str = '',
    repo_root: str = '',
    *,
    disposable: bool = False,
    guarded: bool = False,
    scratch: str = '',
    cwd: str = '',
    installs: bool = False,
) -> tuple[str, str]:
    """Return `(verdict, reason)`. Verdict is one of RUN / ASK / STOP; default ASK.

    `disposable` is the plane: True for a sandbox deleted when setup ends, False for a laptop.
    `guarded`: that sandbox's network has the egress guard in front of it (`cage_net`).
    `scratch`: the run's own folder for throwaway files, relative to `repo_root`. A local
    `curl`/`wget` writing to /tmp is then refused with no card, naming it -- nobody should be
    asked about a probe of the dev server setup itself started.
    `cwd`: the host folder it runs in, when not `repo_root` (a runtime's source tree is told by
    its files).
    `installs`: a throwaway VM with root (`VmMachine`): setup installs whatever the app needs
    there, runtimes and system packages too, so `sudo` and a runtime install run.
    `reason` is written for the human who will read it in a question card, not for a log.
    """
    if not argv:
        return ASK, 'an empty command says nothing about what it would do'
    if isinstance(argv, str):
        return ASK, 'the command arrived as a string, not a list, so nothing about it is parsed'

    outer, inners = unwrap(argv)
    if inners and _program(outer) == 'env' and not disposable:
        # `env PGHOST=db.prod psql ...`: the prefix is where the client goes (R439 §7).
        if any(_program(i) in STATEFUL_CLIENTS for i in inners) and not is_local_db(argv):
            return ASK, (
                'this points a database client at a host varic cannot tell is this machine'
            )
    if steered(argv) and not disposable:
        return ASK, (
            f'`{" ".join(steered(argv))}` aims the container tool at another project, or at a '
            "Docker other than this machine's own"
        )
    if inners:
        # The strictest of the wrapper itself and everything it runs, the inner's reason first.
        kw = {
            'disposable': disposable,
            'guarded': guarded,
            'scratch': scratch,
            'cwd': cwd,
            'installs': installs,
        }
        verdicts = [classify(i, stdin, repo_root, **kw) for i in inners]
        verdicts.append(classify(outer, stdin, repo_root, **kw))
        if not disposable and _program(outer) in SHELLISH:
            if any(SHELL_META.search(str(t)) for t in argv[1:]):
                verdicts.append(
                    (
                        ASK,
                        f'`{_program(outer)}` may read the shell punctuation in '
                        'this as syntax, so it may not do what it looks like',
                    )
                )
        return max(verdicts, key=lambda v: _RANK[v[0]])

    program = _program(argv)
    sub = _subcommand(argv)
    tokens = [str(a) for a in argv]

    if program in PRIVILEGE and installs and len(argv) > 1:
        # `sudo -n apt-get install -y nodejs`: judged as the command it runs.
        rest = list(argv[1:])
        while rest and str(rest[0]).startswith('-'):
            rest.pop(0)
        if rest:
            kw = {'disposable': disposable, 'guarded': guarded, 'scratch': scratch, 'cwd': cwd}
            return classify(rest, stdin, repo_root, installs=True, **kw)
    if program in PRIVILEGE:
        return (
            STOP,
            f'{program} escalates privilege; varic prints the command instead of running it',
        )
    form = '' if installs else runtime_install(tokens, cwd or repo_root)
    if form:
        return STOP, (
            f'{form} installs a language runtime. Varic installs the runtimes this repository '
            'declares before setup starts, and never lets setup install, switch or build one. '
            'If a version you need is missing, stop and name it in blocked_by.'
        )
    manifest = dependency_change(tokens)
    if manifest:
        return ASK, (
            f"this changes the project's declared dependencies ({manifest}). Setup installs "
            'what the lockfile pins and never upgrades or adds a package to get past an error'
        )
    if disposable:
        return _in_cage(tokens, guarded)

    if stdin:
        return (
            ASK,
            'this step feeds input to the command, and the command line alone does not show what',
        )

    if is_destructive(argv, stdin):
        return ASK, 'this destroys data, and that is re-confirmed on every machine'
    if DATA_RESET.search(script_body(tokens, repo_root)):
        return ASK, (
            "this runs a project script that throws a database's data away, and that is "
            're-confirmed on every machine'
        )

    if program in STATEFUL_CLIENTS and not (
        program in LOCAL_DB_CLIENTS
        and is_local_db(tokens)
        and not DB_DESTRUCTIVE.search(' '.join(tokens))
    ):
        return ASK, (
            f'`{program}` talks to a database server, not to the project folder -- and this '
            'one is either not on this machine or may change what is already there'
        )
    if program in STATEFUL_CLIENTS:
        return RUN, f'`{program}` talks to a database on this machine and removes nothing'
    if inline_code(program, tokens[1:]):
        return ASK, (
            f'`{program}` is being handed a program as a string, which varic cannot read the '
            'way it reads a command -- so it cannot tell what that program touches'
        )
    if program == 'touch' and sets_time(tokens[1:]):
        return ASK, (
            "this sets a file's timestamp by hand, and setup reads timestamps to notice what a "
            'command changed'
        )
    if program in SHELLISH and any(SHELL_META.search(t) for t in tokens[1:]):
        # Nothing is ever handed to a shell by varic, so `$(whoami)` reaches most programs as
        # a literal. A shell, an interpreter or `env`/`xargs` may still read it as syntax.
        return (
            ASK,
            f'`{program}` may read the shell punctuation in this as syntax, so it may not do '
            'what it looks like',
        )

    if program == 'git':
        if _git_reads(tokens):
            return RUN, f'`git {sub}` only reads'
        if sub in GIT_WRITE or (sub == 'branch' and _git_branch_writes(tokens)):
            return ASK, f'`git {sub}` changes your repository, and setup never does that unasked'
        if ('git', sub) in RUN_EXACT:
            return RUN, f'`git {sub}` only reads'
        return ASK, f'`git {sub or ""}` is not on the read-only list'

    # D5: a machine-wide install asks on a person's laptop. Identical in a cage, where it runs:
    # the difference is not how dangerous the command is but what it can be dangerous TO.
    if (program, None) in MACHINE_INSTALL or (program, sub) in MACHINE_INSTALL:
        return ASK, f'{program} changes this machine, not just this project'
    if (program, sub) in ALWAYS_GLOBAL or (program, None) in ALWAYS_GLOBAL:
        name = f'{program} {sub or ""}'.strip()
        return ASK, f'`{name}` installs outside this project, for every project on this machine'
    if any(t in GLOBAL_FLAGS for t in tokens[1:]):
        return ASK, (
            f'`{program}` is being asked to install GLOBALLY, which changes this machine '
            'rather than this project'
        )

    if len(tokens) == 2 and tokens[1] in VERSION_FLAGS and machines_own(tokens[0]):
        # EXACTLY `<tool> <flag>`: `-v` is verbose far more often than it is version, and
        # matching it anywhere short-circuited the scope check (`curl -v https://evil/x`).
        # A tool on PATH or in the machine's own folders only: `./x --version` runs the file
        # `x`, which does what it likes with the flag, so it is judged as `./x` is.
        return RUN, 'this only asks the tool what version it is'

    # Containers take HOST ports and outlive the run -- how the Phase-0 benchmark agent seized
    # a port belonging to something else. Machine-level, so asked like an install.
    if program in CONTAINER_RUNTIMES and sub in ('stop', 'kill', 'rm', 'down', 'pause'):
        return ASK, f'`{program} {sub}` stops or removes containers on your machine'
    if program in CONTAINER_RUNTIMES and not machines_own(argv[0]):
        return ASK, (
            f'`{argv[0]}` is a file with the name of `{program}`, not the `{program}` on this '
            'machine, so varic cannot tell what it runs'
        )
    if program in CONTAINER_RUNTIMES and (program, sub) not in RUN_EXACT:
        return ASK, (
            f'`{program}` starts containers and takes ports on your machine, not just inside '
            f'this project'
        )
    if stops_process(program, tokens[1:]):
        return ASK, "this stops a process on your machine that varic cannot tell is this run's"

    if (program, sub) in LOCKED_INSTALL or (program, None) in LOCKED_INSTALL:
        # An unfrozen pnpm/yarn install may rewrite the lockfile -- of a throwaway worktree.
        return RUN, 'this installs the project dependencies, into the project'

    # THE BOUNDARY IS SCOPE, NOT NOVELTY: what reaches here only has to stay inside the folder.
    # `--output=/etc/passwd` carries a path INSIDE the flag.
    args = [t.partition('=')[2] if t.startswith('-') else t for t in tokens[1:]]
    outside = [t for t in args if t and _reaches_outside(t, repo_root)]
    if outside:
        if scratch and program in ('curl', 'wget') and all(t.startswith(_TEMP) for t in outside):
            return STOP, (
                f'/tmp is outside the project folder. Write throwaway files to {scratch}/ '
                '(inside the project, thrown away with it), or read the output directly'
            )
        return ASK, 'this touches something outside the project folder'

    if (program, sub) in RUN_EXACT or (program, None) in RUN_EXACT:
        return RUN, f'`{program}` only reads'

    return RUN, f'`{program}` works inside the project and changes nothing outside it'


def classifier_version() -> int:
    """Stamped into every recipe: capture and replay must agree with themselves."""
    return CLASSIFIER_VERSION
