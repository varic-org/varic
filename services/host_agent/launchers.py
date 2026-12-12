from __future__ import annotations

import logging
import os
import shlex
import shutil
import signal
import subprocess
import time

log = logging.getLogger('varic.host_agent')


TEMPLATE = 'varic-box-runner'

RUNNER_ENV = {
    'PYTHONUNBUFFERED': '1',
    'VARIC_PI_BIN': '/opt/varic-host/agent-clis/bin/pi',
}


def unit_name(work_id) -> str:
    wid = int(work_id)
    if wid <= 0:
        raise ValueError(f'not a work id: {work_id!r}')
    return f'{TEMPLATE}@{wid}.service'


def _signame(n: int) -> str:
    try:
        return signal.Signals(n).name
    except ValueError:
        return f'SIG{n}'


def memory_text(raw: str) -> str:
    """systemd's MemoryMax bytes as '5G' / '12.5G' / '768M'; '' for infinity or unknown."""
    if not str(raw).isdigit():
        return ''
    n = int(raw)
    for unit, size in (('G', 1024**3), ('M', 1024**2)):
        if n >= size:
            return f'{round(n / size, 1):g}{unit}'
    return f'{n}B'


PURGE_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'varic_box_purge.sh')
UNIT_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'varic_box_unit.sh')
UNIT_HELPER = '/opt/varic-box/runner/bin/varic-box-unit'


def _purged(argv, slug: str, where: str, env=None) -> list:
    done = subprocess.run(argv, capture_output=True, text=True, timeout=300, env=env)
    if done.returncode == 0:
        return []
    log.warning('purging %s failed: %s', slug, (done.stderr or done.stdout).strip()[-500:])
    return [os.path.join(where, slug)]


def _quoted(value) -> str:
    return '"' + ''.join('\\' + c if c in '"\\`$' else c for c in str(value)) + '"'


class SystemdLauncher:
    ENV_DIR = '/etc/varic-box-runner'
    LOG_DIR = '/var/log/varic-box'
    CGROUP_ROOT = '/sys/fs/cgroup'
    SLICE = 'varic-box.slice'
    repos_dir = '/var/lib/varic-runner/repos'

    def __init__(self):
        # The runners slice's oom_kill count when each unit started (None: unreadable).
        self._oom_base: dict = {}

    def _env_path(self, work_id) -> str:
        return os.path.join(self.ENV_DIR, f'{int(work_id)}.env')

    def log_path(self, work_id) -> str:
        return os.path.join(self.LOG_DIR, f'{int(work_id)}.log')

    def claude_dir(self, work_id) -> str:
        return '/tmp/varic-claude'  # the unit's own PrivateTmp: systemd deletes it at stop

    def _ctl(self, *argv, check=True) -> subprocess.CompletedProcess:
        return subprocess.run(
            ['systemctl', *argv], capture_output=True, text=True, timeout=60, check=check
        )

    def _unit(self, verb, work_id, check=True) -> subprocess.CompletedProcess:
        unit_name(work_id)
        return subprocess.run(
            ['sudo', '-n', UNIT_HELPER, verb, str(int(work_id))],
            capture_output=True,
            text=True,
            timeout=60,
            check=check,
        )

    def start(self, work_id, env: dict) -> None:
        path = self._env_path(work_id)
        tmp = path + '.tmp'
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
        with os.fdopen(fd, 'w') as fh:
            fh.writelines(f'{k}={_quoted(v)}\n' for k, v in env.items())
        os.replace(tmp, path)
        self._oom_base[int(work_id)] = self._slice_oom_kills()
        self._unit('start', work_id)

    def _slice_oom_kills(self) -> int | None:
        """The slice's memory.events oom_kill: it counts a kill in any runner unit and outlives
        the unit, so it is still there to read once the unit is gone."""
        out = self._ctl('show', self.SLICE, '-p', 'ControlGroup', check=False).stdout
        path = out.strip().partition('=')[2]
        try:
            with open(os.path.join(self.CGROUP_ROOT, path.lstrip('/'), 'memory.events')) as fh:
                return next(int(ln.split()[1]) for ln in fh if ln.startswith('oom_kill '))
        except (OSError, StopIteration, ValueError, IndexError):
            return None

    def _show(self, work_id) -> dict:
        out = self._ctl(
            'show',
            unit_name(work_id),
            '-p',
            'ActiveState,ExecMainCode,ExecMainStatus,Result,MemoryMax',
            check=False,
        ).stdout
        return dict(line.split('=', 1) for line in out.splitlines() if '=' in line)

    def active(self, work_id) -> bool:
        return self._show(work_id).get('ActiveState') in ('active', 'activating', 'deactivating')

    def exit_status(self, work_id) -> tuple:
        """(exit_code, signal). A clean exit's unit is garbage-collected at once and then reads
        as a fresh inactive unit -- ExecMainStatus=0 -- which is the right answer for it."""
        shown = self._show(work_id)
        status = int(shown.get('ExecMainStatus') or 0)
        # ExecMainCode: 1 exited, 2 killed, 3 dumped (siginfo CLD_*).
        if shown.get('ExecMainCode') in ('2', '3'):
            return None, _signame(status)
        return status, ''

    def oom(self, work_id) -> str | None:
        """None unless the kernel killed the unit for memory; then its MemoryMax as a person
        writes it ('' when unlimited). Read before `cleanup`: its reset-failed wipes Result.

        Under OOMPolicy=stop systemd says so (Result=oom-kill). Under OOMPolicy=continue it
        never does: a main process the kernel OOM-killed reads Result=signal, status 9
        (measured, systemd 249). There, a SIGKILLed runner while the slice's oom_kill count
        rose since its start is the OOM; with no start count (adopted after an agent restart,
        or no cgroup v2) nothing is claimed.

        The count is the slice's, shared by every runner: runner A SIGKILLed for another reason
        while runner B was OOM-killed is named OOM too. A host-wide OOM kill in the slice also
        counts, so then "(limit X)" names a limit that was not the one hit."""
        shown = self._show(work_id)
        killed = shown.get('ExecMainCode') in ('2', '3') and shown.get('ExecMainStatus') == '9'
        base = self._oom_base.get(int(work_id))
        if shown.get('Result') == 'oom-kill' or (
            killed and base is not None and (self._slice_oom_kills() or 0) > base
        ):
            return memory_text(shown.get('MemoryMax', ''))
        return None

    def stop(self, work_id) -> None:
        self._unit('stop', work_id, check=False)

    def _units(self, state: str) -> list:
        out = self._ctl(
            'list-units',
            '--plain',
            '--no-legend',
            f'--state={state}',
            f'{TEMPLATE}@*.service',
            check=False,
        ).stdout
        ids = []
        for line in out.splitlines():
            name = line.split(' ', 1)[0]
            wid = name.removeprefix(f'{TEMPLATE}@').removesuffix('.service')
            if wid.isdigit():
                ids.append(int(wid))
        return ids

    def running(self) -> list:
        return self._units('active,activating')

    def leftovers(self) -> list:
        files = {
            int(n[:-4]) for n in os.listdir(self.ENV_DIR) if n[:-4].isdigit() and n.endswith('.env')
        }
        return sorted((files | set(self._units('failed'))) - set(self.running()))

    def purge_repo(self, slug: str) -> list:
        helper = '/opt/varic-box/runner/bin/varic-box-purge'
        return _purged(['sudo', '-n', '-u', 'varic-runner', helper, slug], slug, self.repos_dir)

    def cleanup(self, work_id) -> None:
        self._oom_base.pop(int(work_id), None)
        try:
            os.unlink(self._env_path(work_id))
        except FileNotFoundError:
            pass
        # A failed unit stays listed until reset.
        self._unit('reset-failed', work_id, check=False)


class SubprocessLauncher:
    """The runner forked directly. A one-line `sh` wrapper records the exit status in a file,
    so an adopting supervisor can still read how it ended. `trap : TERM` lets the wrapper
    outlive a stop long enough to write it; a CAUGHT signal resets to default across exec, so
    the runner still dies on TERM -- but a TERM between fork and exec is swallowed, so a stop
    escalates to SIGKILL on the whole group after `STOP_GRACE_S`, as systemd does."""

    WRAP = 'trap : TERM INT; "$@"; echo $? > "$0"'
    STOP_GRACE_S = 10

    def __init__(self, state_dir: str, cmd):
        self.state = state_dir
        self.cmd = shlex.split(cmd) if isinstance(cmd, str) else list(cmd)
        self.repos_dir = os.path.join(state_dir, 'repos')
        self._procs: dict = {}
        self._stopping: dict = {}
        os.makedirs(self.state, exist_ok=True)

    def _path(self, work_id, ext) -> str:
        return os.path.join(self.state, f'{int(work_id)}.{ext}')

    def log_path(self, work_id) -> str:
        return self._path(work_id, 'log')

    def claude_dir(self, work_id) -> str:
        return self._path(work_id, 'claude')

    def start(self, work_id, env: dict) -> None:
        keep = {k: os.environ[k] for k in ('PATH', 'HOME', 'LANG', 'TMPDIR') if k in os.environ}
        argv = [
            *self.cmd,
            'session',
            '--base-url',
            env['VARIC_URL'],
            '--max-concurrency',
            env['VARIC_MAX_CONCURRENCY'],
        ]
        with open(self.log_path(work_id), 'ab') as log_fh:
            proc = subprocess.Popen(
                ['/bin/sh', '-c', self.WRAP, self._path(work_id, 'status'), *argv],
                env={**keep, **RUNNER_ENV, **env},
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        self._procs[int(work_id)] = proc
        with open(self._path(work_id, 'pid'), 'w') as fh:
            fh.write(str(proc.pid))

    def _pid(self, work_id) -> int | None:
        try:
            with open(self._path(work_id, 'pid')) as fh:
                return int(fh.read().strip())
        except (OSError, ValueError):
            return None

    def active(self, work_id) -> bool:
        alive = self._alive(work_id)
        asked = self._stopping.get(int(work_id))
        if alive and asked is not None and time.monotonic() - asked >= self.STOP_GRACE_S:
            self._signal(work_id, signal.SIGKILL)
        return alive

    def _alive(self, work_id) -> bool:
        if os.path.exists(self._path(work_id, 'status')):
            return False
        proc = self._procs.get(int(work_id))
        if proc is not None:
            return proc.poll() is None
        pid = self._pid(work_id)
        if pid is None:
            return False
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True

    def exit_status(self, work_id) -> tuple:
        try:
            with open(self._path(work_id, 'status')) as fh:
                code = int(fh.read().strip())
        except (OSError, ValueError):
            proc = self._procs.get(int(work_id))
            rc = proc.poll() if proc is not None else None
            if rc is not None and rc < 0:
                return None, _signame(-rc)
            return rc, '' if rc is not None else 'SIGKILL'
        if code > 128:
            return None, _signame(code - 128)
        return code, ''

    def oom(self, work_id) -> None:
        """No cgroup of its own to ask: a SIGKILL here is reported as a SIGKILL, never guessed
        to be memory."""
        return None

    def stop(self, work_id) -> None:
        self._stopping.setdefault(int(work_id), time.monotonic())
        self._signal(work_id, signal.SIGTERM)

    def _signal(self, work_id, sig) -> None:
        pid = self._pid(work_id)
        if pid is not None:
            try:
                os.killpg(pid, sig)
            except OSError:
                pass

    def purge_repo(self, slug: str) -> list:
        env = {k: os.environ[k] for k in ('PATH', 'HOME') if k in os.environ}
        env['VARIC_REPOS_DIR'] = self.repos_dir
        return _purged(['/bin/sh', PURGE_SCRIPT, slug], slug, self.repos_dir, env=env)

    def _pids(self) -> list:
        return sorted(
            int(n[:-4]) for n in os.listdir(self.state) if n.endswith('.pid') and n[:-4].isdigit()
        )

    def running(self) -> list:
        return [wid for wid in self._pids() if self.active(wid)]

    def leftovers(self) -> list:
        return [wid for wid in self._pids() if not self.active(wid)]

    def cleanup(self, work_id) -> None:
        self._stopping.pop(int(work_id), None)
        proc = self._procs.pop(int(work_id), None)
        if proc is not None:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass  # subprocess reaps it on the next Popen
        for ext in ('pid', 'status'):
            try:
                os.unlink(self._path(work_id, ext))
            except FileNotFoundError:
                pass
        shutil.rmtree(self.claude_dir(work_id), ignore_errors=True)


def launcher_for(cfg):
    if cfg.launcher == 'subprocess':
        return SubprocessLauncher(cfg.runner_state, cfg.runner_cmd)
    return SystemdLauncher()
