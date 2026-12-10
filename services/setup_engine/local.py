"""WHERE a setup command runs. One seam, two implementations.

The agent, the classifier, the prompt and the verdict are identical on both planes. The only
thing that differs between a laptop and the cloud is *where the command lands* -- a subprocess
in a git worktree, or a process inside a locked-down container. Isolating that difference here
is what stops the cloud plane growing a second copy of the loop, which is how the two planes
drifted apart everywhere else in this product.

It also settles a security question by construction. The obvious cloud design -- put the AGENT
inside the cage -- needs a model credential and a route to the vendor's API from inside gVisor,
which is a materially larger change than this feature deserves. With the seam here the agent
stays on the host where credentials already live, and only the COMMANDS cross into the cage.
Nothing secret ever enters it.

A machine owes six things: resolve a path (and refuse one that escapes), run to completion,
start something long-lived, ask git whether a file is tracked, write a file, and shut down.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile

from setup_core import proc, sandbox
from setup_engine.tracked_guard import _git

log = logging.getLogger(__name__)
#: Said once, by the first command run on this machine itself: never on import, which a box
#: running every command in a cage does too.
UNSANDBOXED = 'setup: no sandbox-exec here, so laptop commands run without the OS sandbox'
_said: list = []


#: The run's own folder for throwaway files, inside the workspace and thrown away with it.
SCRATCH = '.varic-scratch'
#: A foreground command that prints nothing for this long is stopped. Not a wall clock: a
#: slow install still printing runs to its cap (an install on a slow network passed ten
#: minutes while still downloading, and a fixed limit killed it three times).
IDLE_S = 600.0


class LocalMachine:
    """A throwaway copy of the repo on this laptop. What every local capture uses.

    `root` is the workspace, never the person's checkout: `setup_agent` hands it a git worktree
    (or a copy when the folder is not a repo), so a half-finished run leaves nothing behind.
    """

    #: How a command is named in a refusal. Local is the plane where a person is watching.
    where = 'this machine'
    #: D5: this is somebody's laptop. A machine-wide install asks first.
    disposable = False

    #: What a subprocess on THIS machine needs to be able to run at all. It belongs here,
    #: not in the caller: the caller does not know which plane it is talking to, and when it
    #: guessed, the host's PATH, HOME, TMPDIR and NVM_DIR were handed to a Linux container
    #: where none of those paths exist -- losing every binary the image supplies and breaking
    #: anything that honours TMPDIR (npm, pip, mktemp, most bundlers).
    PASSTHROUGH = ('PATH', 'HOME', 'LANG', 'LC_ALL', 'TMPDIR', 'NVM_DIR', 'SHELL', 'USER')

    def __init__(self, root: str, env: dict | None = None, cancel=None):
        self.root = os.path.abspath(root)
        if not self.sandboxed and not _said:
            _said.append(True)
            log.info(UNSANDBOXED)
        #: The run's Stop: a command still running is taken down the moment it is set.
        self.cancel = cancel
        self.env = {
            **{k: os.environ[k] for k in self.PASSTHROUGH if k in os.environ},
            **dict(env or {}),
        }
        #: This run's own temp dir: every command's TMPDIR/TMP/TEMP, and the only temp folder
        #: the sandbox lets it write (never all of /tmp or the per-user folder).
        self.tmp = tempfile.mkdtemp(prefix='varic-setup-tmp-')
        self.env.update(TMPDIR=self.tmp, TMP=self.tmp, TEMP=self.tmp)
        #: Docker's config for a run not given the docker login: no login, no Keychain helper.
        self.docker_config = (
            sandbox.docker_config(self.tmp, self.env.get('HOME', '')) if self.sandboxed else ''
        )

    def use_runtimes(self, prepared) -> None:
        """The store's runtimes (`runtime_prep.Prepared`) first on PATH. Its env carries
        VARIC_RUNTIME_STORE, which makes the sandbox let every command read and run them and
        none write them (`sandbox.profile`)."""
        self.env.update(prepared.env)
        lead = os.pathsep.join(prepared.path_prefix)
        if lead:
            self.env['PATH'] = os.pathsep.join(p for p in (lead, self.env.get('PATH')) if p)

    def resolve(self, rel: str) -> str:
        """An absolute path inside the workspace, or ValueError. Symlinks are resolved first,
        because a link pointing out of the folder is exactly how a containment check is
        usually beaten."""
        target = os.path.realpath(os.path.join(self.root, rel or ''))
        root = os.path.realpath(self.root)
        if target != root and not target.startswith(root + os.sep):
            raise ValueError(f'{rel!r} is outside the project folder')
        return target

    def display(self, path: str) -> str:
        """The path as the CACHE will store it: relative to the workspace root.

        Both sides are realpath'd, and that is the whole point. `resolve()` returns a resolved
        path while `self.root` is merely absolute, and on macOS `/var` is a symlink to
        `/private/var` -- so relpath between the two produced a `../../../..` chain that was
        written into every cache captured in a temp worktree, and refused on replay as
        "outside the project folder". Found by replaying a real captured run.
        """
        return os.path.relpath(os.path.realpath(path), os.path.realpath(self.root))

    #: Every command runs inside the OS sandbox where there is one (`setup_core.sandbox`):
    #: writes only in the project, its temp dirs and caches; no credential folder at all.
    sandboxed = sandbox.available()
    #: The registry logins ('npm', 'pip', 'docker') they let this run read (`registry_login`).
    logins: frozenset = frozenset()

    def _held(self, argv: list) -> list:
        if not self.sandboxed:
            return list(argv)
        return sandbox.wrap(argv, self.root, self.env, logins=self.logins)

    def _env(self) -> dict:
        """What a command sees. Until they grant the docker login, docker reads the login-free
        config; once they have, their own `~/.docker`, which the sandbox then lets it read."""
        if not self.docker_config or 'docker' in self.logins or 'DOCKER_CONFIG' in self.env:
            return self.env
        return {**self.env, 'DOCKER_CONFIG': self.docker_config}

    def run(self, argv: list, *, cwd: str, timeout_s: float, keep: int = 0) -> dict:
        more = {'keep': keep} if keep else {}
        return proc.run_once(
            self._held(argv),
            cwd=cwd,
            env=self._env(),
            timeout_s=timeout_s,
            cancel=self.cancel,
            idle_s=IDLE_S,
            **more,
        )

    def start(self, argv: list, *, cwd: str):
        return proc.start_service(self._held(argv), cwd=cwd, env=self._env())

    def tracked(self, rel: str) -> bool:
        """True when the repository tracks this path. Setup never edits source to get past an
        error, and that is enforced here rather than asked for in a prompt."""
        # Not a repo, or git is unreachable, reads as untracked: refusing every write in a
        # non-git folder would break the ordinary case. `_git` runs with core.fsmonitor off: a
        # workspace's config is the agent's to change, and an fsmonitor hook is code.
        return _git(self.root, 'ls-files', '--error-unmatch', '--', rel) is not None

    def write(self, rel: str, content: str) -> int:
        target = self.resolve(rel)
        os.makedirs(os.path.dirname(target) or self.root, exist_ok=True)
        with open(target, 'w', encoding='utf-8') as fh:
            fh.write(content)
        return len(content)

    def isdir(self, rel: str) -> bool:
        return os.path.isdir(self.resolve(rel))

    def close(self) -> None:
        """The run's own temp dir goes; the workspace belongs to the caller, which removes it."""
        shutil.rmtree(self.tmp, ignore_errors=True)
