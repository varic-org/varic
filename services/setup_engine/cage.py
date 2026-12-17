"""The cloud plane's machine: commands land inside a container, the agent never does.

`CageMachine` satisfies the same six-method contract as `LocalMachine`, so the agent, the
classifier, the prompt, the runbook and the verdict are byte-identical across the two planes.
Only the destination changes. `docs/SETUP_CAGE.md` is the operator's view of the same thing:
the switch, every knob, where the worker may run, and what has and has not been proven.

**Where it runs, and who decides.** `setup_core.flag` is the one parser of
`VARIC_SETUP_CAGE_ENABLED`, read here at construction and by Django when it advertises. It
defaults ON: varic is open source, and a self-hoster's setups run on hardware they own against
repositories they own. varic.ai sets it OFF -- each cloud setup leaves ~2 GB of node_modules
and image layers idling on the box per repository, and customer code beside production data
is the co-location the 2026-09-16 council refused for that deployment. The worker consuming
the `setup` queue may sit on the app box or on any other box pointed at the same redis and DB.

**Why the agent stays outside.** The obvious design is to run the agent in the cage. That needs
a model credential and a route to the vendor's API from inside the container -- a materially
larger security change than this feature earns, and one that puts a secret in the least
trusted place in the system. Here the model call happens on the host, where credentials
already live, and only the command crosses. No MODEL credential enters the container.

The project's own secrets are a different matter: a project that needs `DATABASE_URL` to boot
needs it inside the container. They cross by NAME -- `--env DATABASE_URL`, which podman and
docker read from the environment of the process that spawned them -- so no value is ever
written into the host's command line, where `ps aux` shows it to every user on the box and the
container runtime logs it.

**What the argv ACTUALLY does** (`create_argv`, pinned token by token in
`tests/test_setup_cage.py`): `--cap-drop=ALL`, `no-new-privileges`, a `--read-only` root with
size-capped tmpfses at `/tmp` and an executable `HOME` (caches, corepack's pnpm/yarn, first
on every exec's PATH), pids/memory/cpu caps with swap off, the repo bind-mounted read-write at
`/work/app`, and -- only when the deployment sets them -- `--runtime runsc`, an egress network
with `--dns=none` and the allowlist proxy hint. Shared pieces come from `setup_core.cage_argv`.
Nothing published unless asked; a published port binds loopback only. A read-only root means
`apt-get` and global installs fail with EROFS; the repository and `HOME` work, and the agent
is told so.

**Two host-side reads are made SAFE against the container.** The workspace is a git worktree
whose `.git` is a file the container can replace, so `tracked()` answers from a snapshot taken
before the container starts and never runs git in that directory again; `write()` opens every
path component with `O_NOFOLLOW` from the checkout root down, so a symlink the container
plants after the containment check cannot redirect the write.

**What is proven** by running it, on docker and rootless podman, is `docs/SETUP_CAGE.md`'s
list; the tests below are structural -- they pin the argv and the refusals, and prove nothing.
"""

from __future__ import annotations

import errno
import logging
import os
import shlex
import subprocess
import threading
import time
from collections import deque

from setup_core import compose_app, flag, proc
from setup_engine import cage_net, container
from setup_engine.container import (  # noqa: F401  (re-exported: read as cage.<name>)
    CONTAINER_WALL_S,
    CPUS,
    HOME_DIR,
    HOME_MB,
    MEMORY_MB,
    NPM_CACHE,
    PIDS,
    TMP_MB,
    WORKDIR,
    Runtime,
)
from setup_engine.local import IDLE_S
from setup_engine.tracked_guard import open_within as _open_within

log = logging.getLogger(__name__)
#: What a command that ran out of time reports, as `timeout(1)` does.
TIMED_OUT_EXIT = 124

#: The container CLI and the kill-switch, by name. Both are read through `setup_core.flag`
#: so Django's advertisement and this constructor's refusal cannot disagree.
RUNTIME_ENV = flag.RUNTIME_ENV
ENABLED_ENV = flag.ENABLED_ENV
#: WORKDIR, HOME_DIR, NPM_CACHE and the caps live in `container.py` (re-exported above). Read
#: its docstring before changing a cap: under rootless podman they are DECORATIVE.


class BoxFault(RuntimeError):
    """The box or its container runtime failed, not the project: said as varic's fault."""


class SetupCageDisabled(RuntimeError):
    """Raised when the kill-switch is off. Never caught to mean 'try it anyway'."""


def require_enabled() -> None:
    if not flag.cage_enabled():
        raise SetupCageDisabled(
            f'the setup cage is off on this worker ({ENABLED_ENV} is set false), so nothing was run'
        )


def runtime() -> str:
    return flag.runtime()


def _tracked_files(checkout: str) -> frozenset:
    """Every path git tracks, read ONCE on the host before any container exists."""
    try:
        done = subprocess.run(
            ['git', 'ls-files', '-z'], cwd=checkout, capture_output=True, timeout=60
        )
    except (OSError, subprocess.SubprocessError):
        return frozenset()
    if done.returncode != 0:
        return frozenset()
    return frozenset(p.decode('utf-8', 'surrogateescape') for p in done.stdout.split(b'\0') if p)


class _CageService:
    """A background process inside the container, drained the same way a local one is.

    It is a `<runtime> exec` that stays attached, so the handle we hold is still a local
    Popen -- but what it is attached to lives in the cage. `exit_code()` is the exec's code,
    which is the process's, because exec exits when the process does.
    """

    def __init__(self, popen, ring, reader, name: str):
        self.proc = popen
        self._ring = ring
        self._reader = reader
        self.name = name

    @property
    def pid(self) -> int:
        return self.proc.pid

    def output(self) -> str:
        return ''.join(self._ring)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def exit_code(self):
        return self.proc.poll()

    def stop(self) -> None:
        try:
            self.proc.terminate()
            self.proc.wait(timeout=10)
        except Exception:  # noqa: BLE001 -- teardown never raises into the caller
            try:
                self.proc.kill()
            except Exception:  # noqa: BLE001
                pass


def _drain(stream, ring) -> None:
    try:
        for line in iter(stream.readline, ''):
            ring.append(line)
    except (ValueError, OSError):
        pass


class CageMachine:
    """Commands run inside a container; the agent and its credentials stay on the host."""

    where = 'the cloud sandbox'
    #: D5: thrown away when setup finishes, so a machine-wide install has nothing to
    #: protect here and does not stop to ask.
    disposable = True

    def __init__(
        self,
        checkout: str,
        *,
        image: str,
        name: str = '',
        env: dict | None = None,
        publish: tuple = (),
        runtime: container.Runtime | None = None,
        user: str = '',
        runtimes=None,
        root: str = '',
        volumes=(),
        where: str = '',
    ):
        """`root`: the repository's own image puts the project at its code path (`/app`),
        mounted once, with `volumes` (its dependency folders) over it; '' is `/work/app` plus
        the compose layout. `where`: what the thread calls it."""
        require_enabled()
        # Resolved ONCE, before the container exists, so every later host-side path check
        # is made against a root the container never had a hand in.
        self.checkout = os.path.realpath(os.path.abspath(checkout))
        self.image = image
        self.env = dict(env or {})
        self.publish = tuple(publish)
        #: Where the project's compose file puts its own code (`/app`): mounted there too.
        self.layout = (
            () if root else tuple(compose_app.mountable(compose_app.detect(self.checkout)))
        )
        self.volumes, self.where = tuple(volumes), where or self.where
        #: MEASURED on the box that will run this, or -- for the desktop and the celery
        #: path, which have no probe -- named by `VARIC_SETUP_CAGE_RUNTIME`. A Runtime is
        #: the box's answer and the env var is the deployment's; neither is a guess.
        self.runtime = runtime or container.Runtime(bin=flag.runtime())
        #: `<uid>:<gid>` of the user that has to clean this workspace up afterwards. Empty
        #: on the desktop and under rootless podman; REQUIRED under rootful docker, which
        #: otherwise writes root-owned `node_modules` into the bind mount (measured).
        self.user = user
        self.name = name or f'varic-setup-{int(time.time())}'
        #: The agent is told this path and every containment check is made against it, so the
        #: rules are the same as local -- only the filesystem they apply to is the container's.
        self.root = root or WORKDIR
        #: Snapshot of what the repository tracks, taken while only the host has touched it.
        self._tracked = _tracked_files(self.checkout)
        self._started = False
        self._services: dict = {}
        #: The mark of the foreground command in flight (`container.FG_MARK`), '' between them.
        self._fg = ''
        self._path = ''  # every exec's PATH: `container.BIN_DIR` + the image's, once started
        self.runtimes = runtimes  # `runtime_prep.Prepared`: the store, read-only, first on PATH
        self.network = cage_net.network(self.runtime)  # read once, for its one container
        self.guarded = bool(self.network)  # a named network is guarded (`cage_net`)

    # -- the container ----------------------------------------------------------------------
    def create_argv(self) -> list:
        """The argv that starts the container. Pure, so a test can read it without a daemon.
        Built by `container.run_argv`, which both callers share: the desktop never gets here
        at all (D4 -- `machine=None` runs natively) and the box and the celery path must not
        be able to build two different cages."""
        return container.run_argv(
            self.runtime,
            image=self.image,
            name=self.name,
            workspace=self.checkout,
            # By NAME, never `NAME=value`: the value travels through `_spawn_env()` so no
            # project secret is ever on the host's command line.
            env_names=tuple(self.env),
            publish=self.publish,
            user=self.user,
            network=self.network,
            proxy=flag.proxy(),
            oci_runtime=flag.oci_runtime(),
            mounts=tuple(self.runtimes.mounts) if self.runtimes else (),
            extra_env=tuple(sorted(self.runtimes.env.items())) if self.runtimes else (),
            layout=self.layout,
            root=self.root,
            volumes=self.volumes,
        )

    def start_container(self) -> None:
        if self._started:
            return
        done = subprocess.run(
            self.create_argv(),
            capture_output=True,
            text=True,
            timeout=300,
            env=self._spawn_env(),
        )
        if done.returncode != 0:
            raise BoxFault(
                f'the sandbox did not start: {(done.stderr or done.stdout or "").strip()[:400]}'
            )
        self._started = True
        # A bind mount the daemon cannot see arrives as an EMPTY directory, never an error: the
        # agent then reads "no project here" and blames the person (real box, 2026-09-27).
        seen = subprocess.run(
            [self.runtime.bin, 'exec', self.name, 'ls', '-A', self.root],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if os.listdir(self.checkout) and not (seen.stdout or '').strip():
            raise BoxFault(
                f'the container sees an empty project folder -- {self.checkout} did not reach it '
                f'({(seen.stderr or "").strip()[:200] or "mounted empty"})'
            )
        prefix = self.runtimes.path_prefix if self.runtimes else ()
        self._path = container.exec_path(self.runtime.bin, self.name, prefix, self.root)

    def _exec_argv(self, argv: list, *, cwd: str, mark: str = '') -> list:
        out = [self.runtime.bin, 'exec', '--workdir', cwd or self.root]
        if mark:
            out += ['--env', f'{container.FG_MARK}={mark}']
        if self._path:
            out += ['--env', f'PATH={self._path}']
        out += self._env_flags()
        return [*out, self.name, *argv]

    def _env_flags(self) -> list:
        """`--env NAME`, never `--env NAME=value`, for the PROJECT's variables.

        Both podman and docker read a bare `--env NAME` from the environment of the process
        that spawned them, so the value travels through `_spawn_env()` and NEVER appears on
        the host's command line. It used to: every project secret was rendered into argv,
        which `ps aux` shows to every user on the box and which the container runtime logs.
        """
        out: list = []
        for key in sorted(self.env):
            out += ['--env', key]
        return out

    def _spawn_env(self) -> dict:
        """The environment podman itself is launched with: this process's, plus the values.

        The container receives them because of `--env NAME`; the host command line does not.
        """
        return {**os.environ, **{k: str(v) for k, v in self.env.items()}}

    # -- the six-method contract ------------------------------------------------------------
    def resolve(self, rel: str) -> str:
        """Containment against the CONTAINER's workdir. `os.path` is used only as a string
        normaliser here -- the path is never touched on the host, where it does not exist."""
        joined = os.path.normpath(os.path.join(self.root, rel or ''))
        if joined != self.root and not joined.startswith(self.root.rstrip('/') + '/'):
            raise ValueError(f'{rel!r} is outside the project folder')
        return joined

    def display(self, path: str) -> str:
        return os.path.relpath(path, self.root)

    def interrupt(self) -> None:
        """Stop pressed: end the foreground command in flight, in the container, now."""
        if self._fg and self._started:
            self._end(self._fg)

    def _end(self, mark: str) -> bool:
        """End every process of the command marked `mark` inside the container. Killing the
        host's `exec` client leaves them running. True when none is left."""
        try:
            done = subprocess.run(
                container.kill_argv(self.runtime.bin, self.name, mark),
                capture_output=True,
                text=True,
                timeout=60,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return done.returncode == 0 and (done.stdout or '').strip() == '0'

    def run(self, argv: list, *, cwd: str, timeout_s: float) -> dict:
        self.start_container()
        self._fg = os.urandom(8).hex()
        try:
            # The laptop's own runner (`proc.run_once`): the same idle and prompt stop on both
            # planes. Ending the host's `exec` client leaves the command running inside.
            done = proc.run_once(
                self._exec_argv(argv, cwd=cwd, mark=self._fg),
                env=self._spawn_env(),
                timeout_s=timeout_s,
                idle_s=IDLE_S,
            )
            if done.get('timed_out'):
                # docker's `exec` client exits 0 when it is ended, so a 300 s pip install that
                # was cut off read as "ok" and counted as progress (ttyu, 2026-12-16): a command
                # that did not finish never reports success.
                if not done.get('exit_code'):
                    done['exit_code'] = TIMED_OUT_EXIT
                ended = self._end(self._fg)
                done['output'] += '\nin the sandbox ' + (
                    'it was ended' if ended else 'it could not be ended and may still be running'
                )
            return done
        finally:
            self._fg = ''

    def start(self, argv: list, *, cwd: str):
        self.start_container()
        popen = subprocess.Popen(  # noqa: S603 -- argv list, never a shell string
            self._exec_argv(argv, cwd=cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=self._spawn_env(),
        )
        ring: deque = deque(maxlen=400)
        reader = threading.Thread(target=_drain, args=(popen.stdout, ring), daemon=True)
        reader.start()
        service = _CageService(popen, ring, reader, ' '.join(argv)[:60])
        self._services[id(service)] = service
        return service

    def tracked(self, rel: str) -> bool:
        """Answered from the snapshot, never by running git in a container-touched directory.

        The workspace is a git worktree, so its `.git` is a FILE naming the real gitdir. The
        container has that file read-write and can replace it with a directory carrying a
        `core.fsmonitor` or `core.pager` -- which git on the HOST would then execute, as this
        worker's user. So git ran once, at construction, and this is a set lookup.
        """
        return os.path.normpath(rel or '') in self._tracked

    def write(self, rel: str, content: str) -> int:
        """Written on the HOST side of the bind mount, so it needs no tooling in the image.

        The path is resolved against the container's workdir first, so the containment rule is
        the one the agent was told about -- then mapped back to the mount. The open itself
        refuses a symlink at every component (`_open_within`), because the container owns
        the mount and can plant one between this check and the write.
        """
        inside = self.resolve(rel)
        rel_inside = os.path.relpath(inside, self.root)
        target = os.path.join(self.checkout, rel_inside)
        real = os.path.realpath(target)
        if real != self.checkout and not real.startswith(self.checkout + os.sep):
            raise ValueError(f'{rel!r} is outside the project folder')
        try:
            fd = _open_within(self.checkout, rel_inside)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.EMLINK):
                raise ValueError(f'{rel!r} is outside the project folder') from exc
            raise
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            fh.write(content)
        return len(content)

    def fetch(self, url: str, timeout_s: float) -> tuple[int, str]:
        """`http_ok`'s question, asked inside the container (`container.PROBE_SH`). A probe
        that cannot run at all is the box's fault, never the project's."""
        from setup_core.predicates import Unanswered

        try:
            done = subprocess.run(
                container.probe_argv(self.runtime.bin, self.name, url, timeout_s),
                capture_output=True,
                text=True,
                timeout=timeout_s + 30,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise BoxFault(f'the app check could not run in the sandbox: {exc}') from None
        status, _, body = (done.stdout or '').partition('\n')
        if done.returncode != 0 or not status.strip().isdigit():
            why = (done.stderr or done.stdout or '').strip()[:300] or f'exit {done.returncode}'
            raise BoxFault(f'the app check could not run in the sandbox: {why}')
        if status.strip() == '000':
            raise Unanswered('nothing answered inside the sandbox')
        return int(status), body

    def isdir(self, rel: str) -> bool:
        inside = self.resolve(rel)
        return os.path.isdir(os.path.join(self.checkout, os.path.relpath(inside, self.root)))

    def close(self) -> None:
        for service in list(self._services.values()):
            service.stop()
        self._services.clear()
        if not self._started:
            return
        try:
            subprocess.run(
                # `--volumes`: a forced remove leaves `--rm`'s anonymous volumes behind on docker.
                [self.runtime.bin, 'rm', '--force', '--volumes', self.name],
                capture_output=True,
                timeout=120,
            )
        except (OSError, subprocess.SubprocessError):
            log.warning('setup cage: %s could not be removed', self.name)
        self._started = False


def describe(machine) -> str:
    """One line for a runbook: what a person needs to reproduce what was proven.

    A setup verified in a container is NOT the same claim as one verified on a machine, and the
    runbook has to say which -- the same discipline as PARTIAL. A teammate replaying a
    container recipe needs the runtime too.
    """
    if isinstance(machine, CageMachine):
        return (
            f'Verified inside a `{machine.image}` container, not directly on a machine. '
            'Reproducing this needs a container runtime.'
        )
    return 'Verified directly on the machine that ran it.'


def cage_command(machine, argv: list) -> str:
    """The same command as a person would type it, for the runbook."""
    if isinstance(machine, CageMachine):
        return shlex.join([machine.runtime.bin, 'exec', machine.name, *argv])
    return shlex.join(argv)


def summary(machine) -> dict:
    """Where the run happened, stored beside the runbook; a VM run names its template."""
    if getattr(machine, 'plane', '') == 'vm':
        return {'where': 'vm', 'template': getattr(machine, 'template', '') or ''}
    if isinstance(machine, CageMachine):
        return {
            'where': 'cage',
            'image': machine.image,
            'runtime': machine.runtime.bin,
            'oci_runtime': flag.oci_runtime() or 'default',
            'network': machine.network or 'default',
            'workdir': machine.root,
        }
    return {'where': 'local'}
