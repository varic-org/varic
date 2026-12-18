"""The VM plane's machine: commands land inside a throwaway Linux VM that has Docker.

`VmMachine` keeps `CageMachine`'s contract (`run`, `start`, `write`, `fetch`, `resolve`,
`isdir`, `tracked`, `display`, `interrupt`, `close`), so the agent, the classifier, the
end-checks and the runbook are unchanged. Only the destination differs, and with it what the
project may do: the VM is the wall, so inside it the repository's own `docker compose`,
Elasticsearch and `apt-get` run as its README says (docs/SETUP_VM_PLAN.md).

**How commands cross.** Over SSH, the one door every VM technology offers (Lima, QEMU,
Firecracker). `ssh` is the argv prefix that reaches the VM, e.g. `ssh -F cfg varic-vm`. Nothing
is shared between the worker and the VM: the checkout is copied in once with tar, a file is
written by piping its content into the VM, and the project's secrets travel in an env file
written through stdin (mode 600) -- never on a command line on either side.

**Tracked files are guarded inside the VM.** The VM copy is a fresh `git init` of the
checkout, so `VmGuard` answers `TrackedGuard`'s questions with git there: what a command changed
(`git diff --name-only HEAD`) and putting it back (`git checkout HEAD --`). The worker's own
checkout is never touched by the VM, so a host-side guard would see nothing.
"""

from __future__ import annotations

import logging
import os
import shlex
import subprocess
import threading
from collections import deque

from setup_core import proc
from setup_engine import container
from setup_engine.cage import TIMED_OUT_EXIT, BoxFault, _CageService, _drain, _tracked_files
from setup_engine.local import IDLE_S

log = logging.getLogger(__name__)

#: Where the env file lives inside the VM, relative to its HOME.
ENV_FILE = '.varic/env'
#: ssh's own failure code: the VM did not answer, which is never the project's fault.
SSH_FAILED = 255


#: Test tools that fetch a browser while installing. Running the app never needs one, and
#: the fetch is hundreds of MB that stalled two live setups on a slow line (Cypress,
#: 2026-12-18). The project's own value wins.
NO_TEST_BROWSERS = {
    'CYPRESS_INSTALL_BINARY': '0',
    'PUPPETEER_SKIP_DOWNLOAD': '1',
    'PUPPETEER_SKIP_CHROMIUM_DOWNLOAD': '1',
    'PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD': '1',
}


def env_file(env: dict) -> str:
    """The project's variables as a POSIX shell file, every value single-quoted."""
    env = {**NO_TEST_BROWSERS, **env}
    return ''.join(f'export {k}={shlex.quote(str(v))}\n' for k, v in sorted(env.items()))


def remote(argv: list, *, cwd: str, mark: str = '') -> str:
    """The one shell line ssh hands the VM: into the folder, the env, then the command."""
    lead = f'cd {shlex.quote(cwd)} && set -a && . "$HOME/{ENV_FILE}" && set +a && '
    if mark:
        lead += f'export {container.FG_MARK}={shlex.quote(mark)} && '
    return lead + 'exec ' + shlex.join(argv)


class _VmService(_CageService):
    """A background command in the VM. Ending the local ssh client leaves the process running
    there, so stop ends it by its mark as well."""

    def __init__(self, popen, ring, reader, name: str, end):
        super().__init__(popen, ring, reader, name)
        self._end = end

    def stop(self) -> None:
        self._end()
        super().stop()


class VmGuard:
    """`TrackedGuard`'s four answers, from git inside the VM (`changed`, `restore`, `keep`,
    `pristine`). Git there runs on the VM's own files and config, which is the VM's business:
    nothing it does reaches the worker."""

    def __init__(self, machine: VmMachine):
        self.m = machine
        self.root = machine.root
        self._kept: set = set()

    def _git(self, *args: str):
        line = shlex.join(['git', '-C', self.m.root, '-c', 'core.quotepath=off', *args])
        return self.m._ssh(line, timeout=120)

    def changed(self) -> list:
        done = self._git('diff', '--name-only', '-z', 'HEAD')
        if done.returncode != 0:
            return []
        names = (p.decode('utf-8', 'surrogateescape') for p in done.stdout.split(b'\0') if p)
        return sorted(n for n in names if n not in self._kept)

    def restore(self, files) -> list:
        files = list(files)
        if not files:
            return []
        done = self._git('checkout', 'HEAD', '--', *files)
        return [] if done.returncode == 0 else files

    def keep(self, files) -> None:
        self._kept.update(files)

    def pristine(self, rel: str) -> bool:
        if rel in self._kept:
            return False
        done = self._git('diff', '--quiet', 'HEAD', '--', rel)
        listed = self._git('ls-files', '--error-unmatch', '--', rel)
        return done.returncode == 0 and listed.returncode == 0


#: On every container a foreground command starts, so ending the command ends them (`_end`).
FG_LABEL = 'varic.fg'
_COMPOSE_VALUED = frozenset({'-f', '--file', '-p', '--project-name', '--project-directory',
                             '--env-file', '--profile', '--ansi', '--progress', '--parallel'})  # fmt: skip


def labelled(argv: list, mark: str) -> list:
    """`docker run` / `docker compose run` with Varic's label added; anything else as it is.
    Only what runs, never what is recorded: the runbook keeps the command as the agent wrote it."""
    argv = [str(a) for a in argv]
    at = 1 if argv[:1] in (['sudo'], ['env']) else 0
    while at and at < len(argv) and '=' in argv[at] and not argv[at].startswith('-'):
        at += 1  # `env K=V docker run`: the shell's own prefix for this command's settings
    if argv[at : at + 1] != ['docker']:
        return argv
    at += 1
    if argv[at : at + 1] == ['compose']:
        at += 1  # past compose's own options (`-f x.yml -p app`) to its subcommand
        while at < len(argv) and argv[at].startswith('-'):
            at += 2 if argv[at] in _COMPOSE_VALUED and '=' not in argv[at] else 1
    if argv[at : at + 1] != ['run']:
        return argv
    return [*argv[: at + 1], '--label', f'{FG_LABEL}={mark}', *argv[at + 1 :]]


class VmMachine:
    """Commands run inside a VM over SSH; the agent and its credentials stay on the worker."""

    where = 'a throwaway VM'
    plane = 'vm'
    #: Thrown away (or cloned from a template) per run: machine-wide installs need no yes.
    disposable = True
    #: True once the VM's egress firewall is read back (`vm_template.EGRESS_TABLE`): then, as in
    #: a guarded cage, inline code and network clients run without asking. A VM without it is
    #: asked about them, because it can reach the host and its network.
    guarded = False
    #: Root in a machine nobody keeps: setup installs whatever the app needs, runtimes too
    #: (`classify(installs=)`), and a runtime it installed is no fault (`runtime_audit`).
    installs = True

    def __init__(
        self, checkout: str, *, ssh: list, env: dict | None = None, name: str = '', via=(),
        memory: tuple = (),
    ):  # fmt: skip
        if not ssh:
            raise BoxFault('no VM to run setup in: the worker named no ssh target')
        self.checkout = os.path.realpath(os.path.abspath(checkout))
        self.ssh = list(ssh)
        #: The argv that reaches the machine `ssh` runs on, when that is not this one (a worker
        #: beside its VM host): `ssh` and the line then cross it as one quoted command.
        self.via = list(via)
        #: The template this run was saved as (`vm_run.SetupVm.finish`), once it was.
        self.template = ''
        #: `(GB, the most this worker gives, kind)` (`vm_run.SetupVm.memory`); () when unknown.
        self.memory = tuple(memory)
        #: Something in the VM was killed for memory (`shell_checks.out_of_memory`).
        self.oom = False
        self.oom_seen: set = set()
        self.env = dict(env or {})
        self.name = name or 'app'
        self._tracked = _tracked_files(self.checkout)
        self._started = False
        self._sent_env = None
        self._fg = ''
        self._services: dict = {}
        self.root = ''

    # -- the VM -----------------------------------------------------------------------------
    def _argv(self, line: str) -> list:
        argv = [*self.ssh, line]
        return [*self.via, shlex.join(argv)] if self.via else argv

    def _ssh(self, line: str, *, stdin: str | bytes | None = None, timeout: float = 120):
        data = stdin.encode() if isinstance(stdin, str) else (stdin or b'')  # never ours
        try:
            return subprocess.run(
                self._argv(line), input=data, capture_output=True, timeout=timeout
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise BoxFault(f'the VM did not answer: {exc}') from None

    def _ok(self, line: str, what: str, **kw) -> str:
        done = self._ssh(line, **kw)
        if done.returncode != 0:
            why = (done.stderr or done.stdout or b'').decode(errors='replace').strip()[:400]
            raise BoxFault(f'{what} in the VM failed: {why or f"exit {done.returncode}"}')
        return done.stdout.decode(errors='replace')

    def start_container(self) -> None:
        """Copy the checkout into a fresh folder in the VM and make it a git repository."""
        if self._started:
            return
        home = self._ok('printf %s "$HOME"', 'reading HOME').strip()
        if not home.startswith('/'):
            raise BoxFault(f'the VM gave no home folder ({home!r})')
        self.root = f'{home}/varic/{self.name}'
        q = shlex.quote(self.root)
        self._ok(f'rm -rf {q} && mkdir -p {q} "$HOME/.varic"', 'making the project folder')
        packed = subprocess.run(
            ['tar', '-C', self.checkout, '--exclude=./.git', '-czf', '-', '.'],
            capture_output=True,
            timeout=600,
            env={**os.environ, 'COPYFILE_DISABLE': '1'},
        )
        if packed.returncode != 0:
            raise BoxFault(f'packing the project failed: {packed.stderr.decode()[:300]}')
        # As root (a Sysbox box) tar would keep the worker's uid, and git then refuses the folder.
        self._ok(f'tar --no-same-owner -xzf - -C {q} 2>/dev/null', 'copying the project',
                 stdin=packed.stdout,
                 timeout=900)  # fmt: skip
        self._ok(
            f'cd {q} && git init -q && git add -A && git -c user.name=varic '
            '-c user.email=setup@varic.invalid commit -qm checkout',
            'recording the checkout',
            timeout=300,
        )
        self._started = True
        self.guarded = self._guarded()
        self._send_env()
        # Kills before this run are not this run's: `/proc/vmstat` counts since the VM booted.
        try:
            self.oom_seen.update(self.oom_killed())
        except Exception:  # noqa: BLE001 -- a check that cannot run says nothing
            pass

    def oom_killed(self) -> list:
        """Containers in the VM that Docker records as killed for memory, then `#N` for each
        kill the box's kernel counted: a child of a `docker run --rm` build (Next.js's worker,
        live 2026-12-18) dies for memory while its container exits 1 with OOMKilled false."""
        done = self._ssh(
            'd=docker; docker info >/dev/null 2>&1 || d="sudo -n docker"; '
            'ids=$($d ps -aq --filter status=exited); [ -z "$ids" ] || '
            "$d inspect --format '{{.Name}} {{.State.OOMKilled}}' $ids; "
            "(grep -s '^oom_kill ' /sys/fs/cgroup/memory.events || grep -s '^oom_kill ' "
            '/proc/vmstat) | sed "s/^oom_kill /#kills /"',
            timeout=60,
        )
        rows = [r.partition(' ') for r in done.stdout.decode(errors='replace').splitlines()]
        names = sorted(n.lstrip('/') for n, _, k in rows if k == 'true')
        kills = next((int(k) for n, _, k in rows if n == '#kills' and k.isdigit()), 0)
        return names + [f'#{i}' for i in range(1, kills + 1)]

    def _guarded(self) -> bool:
        from setup_engine.vm_template import EGRESS_TABLE

        return self._ssh(f'sudo -n nft list table inet {EGRESS_TABLE}', timeout=60).returncode == 0

    def _send_env(self) -> None:
        """(Re)write the env file when the variables changed: saved secrets update `env`."""
        if self._sent_env == self.env:
            return
        self._ok(
            f'umask 077 && cat > "$HOME/{ENV_FILE}"',
            'writing the env file',
            stdin=env_file(self.env),
        )
        self._sent_env = dict(self.env)

    def _end(self, mark: str) -> bool:
        # Killing `docker run` leaves its container running in dockerd: a timed-out `npm ci`
        # kept going beside each retry, three in one folder (live 2026-12-18). It goes too.
        gone = (
            'd=docker; docker info >/dev/null 2>&1 || d="sudo -n docker"; '
            f'ids=$($d ps -q --filter label={FG_LABEL}={mark}); '
            '[ -z "$ids" ] || $d rm -f $ids >/dev/null 2>&1; '
        )
        done = self._ssh(gone + shlex.join(['sh', '-c', container.KILL_SH, 'sh', mark]), timeout=90)
        return done.returncode == 0 and done.stdout.decode().strip() == '0'

    # -- the contract -----------------------------------------------------------------------
    def resolve(self, rel: str) -> str:
        self.start_container()
        joined = os.path.normpath(os.path.join(self.root, rel or ''))
        if joined != self.root and not joined.startswith(self.root.rstrip('/') + '/'):
            raise ValueError(f'{rel!r} is outside the project folder')
        return joined

    def display(self, path: str) -> str:
        return os.path.relpath(path, self.root)

    def interrupt(self) -> None:
        if self._fg and self._started:
            self._end(self._fg)

    def run(self, argv: list, *, cwd: str, timeout_s: float) -> dict:
        self.start_container()
        self._send_env()
        self._fg = os.urandom(8).hex()
        try:
            line = remote(labelled(argv, self._fg), cwd=cwd or self.root, mark=self._fg)
            done = proc.run_once(self._argv(line), env=dict(os.environ), timeout_s=timeout_s,
                                 idle_s=IDLE_S)  # fmt: skip
            if done.get('timed_out'):
                # Ending the ssh client reads as 255 (or 0): never as the command's own code.
                done['exit_code'] = TIMED_OUT_EXIT
                ended = self._end(self._fg)
                done['output'] += '\nin the VM ' + (
                    'it was ended' if ended else 'it could not be ended and may still be running'
                )
            elif done.get('exit_code') == SSH_FAILED:
                done['output'] += '\n(exit 255 is usually ssh itself: the VM may not have answered)'
            return done
        finally:
            self._fg = ''

    def start(self, argv: list, *, cwd: str):
        self.start_container()
        self._send_env()
        mark = os.urandom(8).hex()
        popen = subprocess.Popen(  # noqa: S603 -- argv list, never a host shell string
            self._argv(remote(argv, cwd=cwd or self.root, mark=mark)),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        ring: deque = deque(maxlen=400)
        reader = threading.Thread(target=_drain, args=(popen.stdout, ring), daemon=True)
        reader.start()
        service = _VmService(popen, ring, reader, ' '.join(argv)[:60], lambda: self._end(mark))
        self._services[id(service)] = service
        return service

    def tracked_guard(self) -> VmGuard:
        self.start_container()
        return VmGuard(self)

    def tracked(self, rel: str) -> bool:
        return os.path.normpath(rel or '') in self._tracked

    def write(self, rel: str, content: str) -> int:
        path = self.resolve(rel)
        q = shlex.quote(path)
        self._ok(f'mkdir -p "$(dirname {q})" && cat > {q}', 'writing a file', stdin=content)
        return len(content)

    def fetch(self, url: str, timeout_s: float) -> tuple[int, str]:
        """`http_ok`'s question, asked inside the VM, where the app's ports are."""
        from setup_core.predicates import Unanswered

        t = str(int(max(1, timeout_s)))
        argv = ['sh', '-c', container.PROBE_SH, 'sh', url, t, container.PROBE_NODE,
                container.PROBE_PY]  # fmt: skip
        done = self._ssh(shlex.join(argv), timeout=timeout_s + 30)
        out = done.stdout.decode(errors='replace')
        status, _, body = out.partition('\n')
        if done.returncode != 0 or not status.strip().isdigit():
            why = (done.stderr or done.stdout or b'').decode(errors='replace').strip()[:300]
            raise BoxFault(f'the app check could not run in the VM: {why or done.returncode}')
        if status.strip() == '000':
            raise Unanswered('nothing answered inside the VM')
        return int(status), body

    def isdir(self, rel: str) -> bool:
        return self._ssh(f'test -d {shlex.quote(self.resolve(rel))}').returncode == 0

    def close(self) -> None:
        """Stops what this run started. The VM itself, and what compose left running in it,
        belong to whoever made the VM: a template is saved from that state."""
        for service in list(self._services.values()):
            service.stop()
        self._services.clear()
