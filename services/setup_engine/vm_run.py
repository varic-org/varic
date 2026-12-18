"""One setup's own box: made fresh, saved as the project's template once verified, then gone.

Nothing to switch on: `choose` looks at the machine and picks the strongest box it can run.
  - a Mac, or Linux with /dev/kvm, and Lima: a VM (`vm_template.Lima`);
  - Linux with Docker's `sysbox-runc` runtime: a system container (`vm_sysbox.Sysbox`);
  - otherwise, or under 16 GB of memory (15 GiB as reported): no box, and setup runs in the cage as before.
Its size comes from the worker at that moment: its cores and memory, the other live boxes and
what the project needed last time (`vm_size`, whose docstring is the rule).
install_host_agent.sh lays down Lima or Sysbox on a worker, whichever the machine can take.
Only a worker's setup (`host_agent.setup_unit`) uses a box; the desktop app sets a local project
up in the person's own folder (`setup_unit_local`).

Each setup gets a new box (`varic-setup-p<project>-w<work>`); a run that ends verified is
saved as `varic-tpl-p<project>-w<work>` and the project's older templates are deleted, so a
project has one template: the last verified setup. The setup box is always deleted at the
end. The template keeps what the setup left: the app's images, its database, and the env file
with the project's secrets (fresh secrets per copy are not done yet: docs/SETUP_VM_PLAN.md).
`VARIC_SETUP_VM_HOST` (tests and development only) is the ssh argv to another machine whose
box backend to use.
"""

from __future__ import annotations

import logging
import os
import re
import shlex
import subprocess
import threading

from setup_engine import vm_size
from setup_engine.cage import BoxFault
from setup_engine.vm import VmMachine
from setup_engine.vm_template import TEMPLATE_PREFIX, Lima, Size, VmError

log = logging.getLogger(__name__)

HOST_ENV = 'VARIC_SETUP_VM_HOST'
SETUP_PREFIX = 'varic-setup-'
GIB = 1 << 30
#: Below this a box would starve the machine it runs on (a large repository needed 12 GB). A
#: "16 GB" server reports ~15.6 GiB, so the line is drawn at 15 (install_host_agent.sh too).
MIN_MEMORY = 15 * GIB
#: What the machine is, in one shell line that runs the same here or over ssh: its kind, cores,
#: memory (total, and free now on Linux), and the memory ceilings of its live setup boxes and
#: copies (`held_*`, bytes).
PROBE = r"""echo os=$(uname -s)
[ -r /dev/kvm ] && [ -w /dev/kvm ] && echo kvm=1
for p in "$(command -v limactl)" "$HOME/.varic/lima/bin/limactl" /opt/varic-host/lima/bin/limactl \
  /opt/homebrew/bin/limactl /usr/local/bin/limactl; do [ -x "$p" ] && { echo lima=$p; break; }; done
command -v docker >/dev/null 2>&1 && echo runtimes=$(docker info --format \
  '{{range $k, $v := .Runtimes}}{{$k}},{{end}}' 2>/dev/null)
echo mem=$(sysctl -n hw.memsize 2>/dev/null || awk '/MemTotal/ {print $2 * 1024}' /proc/meminfo)
echo cores=$(sysctl -n hw.ncpu 2>/dev/null || nproc 2>/dev/null)
echo avail=$(awk '/MemAvailable/ {print $2 * 1024}' /proc/meminfo 2>/dev/null)
ours='^varic-(setup|copy)-'
b=$(docker ps --format '{{.Names}}' 2>/dev/null | grep -E "$ours")
[ -n "$b" ] && echo held_docker=$(docker inspect --format '{{.HostConfig.Memory}}' $b | \
  awk '{s += $1} END {print s + 0}')
for p in "$(command -v limactl)" "$HOME/.varic/lima/bin/limactl" /opt/varic-host/lima/bin/limactl \
  /opt/homebrew/bin/limactl /usr/local/bin/limactl; do [ -x "$p" ] && { echo held_lima=$("$p" \
  list --format '{{.Name}} {{.Status}} {{.Memory}}' 2>/dev/null | awk -v o="$ours" \
  '$2 == "Running" && $1 ~ o {s += $3} END {print s + 0}'); break; }; done"""
#: Boxes sized but not made yet, by name: a second setup sizing at the same moment counts them
#: (`docker ps` cannot see a box before it exists). One worker process runs its setups.
_PENDING: dict[str, int] = {}
_SIZING = threading.Lock()


def probe(prefix=()) -> dict:
    argv = ['sh', '-c', PROBE]
    if prefix:
        argv = [*prefix, shlex.join(argv)]
    try:
        out = subprocess.run(argv, capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    return dict(ln.split('=', 1) for ln in out.splitlines() if '=' in ln)


def _int(facts: dict, key: str) -> int:
    try:
        return int(facts.get(key) or 0)
    except ValueError:
        return 0


def choose(facts: dict, *, prefix=(), project_id=None, held: int = 0):
    """The box this machine can run now, sized (`vm_size`), or None (the cage). `project_id`
    reads what that project's last verified setup needed; `held`: bytes promised to boxes
    being made."""
    from setup_engine.vm_sysbox import RUNTIME, Sysbox

    total = _int(facts, 'mem')
    if total < MIN_MEMORY:
        return None
    mac = facts.get('os') == 'Darwin'
    lima = facts.get('lima', '')
    if lima and (mac or facts.get('kvm')):
        box = Lima(limactl=lima, prefix=prefix)
    elif RUNTIME in (facts.get('runtimes') or '').split(','):
        box = Sysbox(prefix=prefix)
    else:
        return None
    peak = 0
    if project_id is not None:
        try:
            peak = box.peak_mb(template_prefix(project_id))
        except VmError as exc:
            log.warning(
                'the last setup memory of project %s could not be read: %s', project_id, exc
            )
    held += _int(facts, 'held_docker') + _int(facts, 'held_lima')
    gb = vm_size.memory_gb(
        box.KIND, total=total, avail=_int(facts, 'avail'), held=held, peak_mb=peak
    )
    if not gb:
        return None
    box.size = Size(cpus=vm_size.cpus(_int(facts, 'cores')), memory_gb=gb)
    #: What the person is told this worker can give (`vm_size.short_of_memory`).
    box.most_gb = vm_size.most_gb(box.KIND, total)
    box.learned = bool(peak) and gb == vm_size.fit_gb(peak)
    return box


def _slug(value) -> str:
    """Lima names are short and plain; Lima keeps a socket under the name's folder."""
    return re.sub(r'[^a-z0-9]+', '-', str(value).lower()).strip('-')[:12] or 'x'


def template_prefix(project_id) -> str:
    """Every template of one project starts with this (the `-w` keeps p1 apart from p12)."""
    return f'{TEMPLATE_PREFIX}p{_slug(project_id)}-w'


class SetupVm:
    def __init__(self, box, *, project_id, work_id):
        #: `vm_template.Lima` or `vm_sysbox.Sysbox`: the same six calls.
        self.box = box
        self.project_id = project_id
        work = _slug(work_id)
        self.name = f'{SETUP_PREFIX}p{_slug(project_id)}-w{work}'
        self.template = template_prefix(project_id) + work
        self.made = False
        self.vm: VmMachine | None = None

    def machine(self, checkout: str, *, env: dict | None = None) -> VmMachine:
        """A `VmMachine` in this setup's VM, made (and guarded) on first use."""
        try:
            if not self.made:
                self._forget(self.name)  # left by a worker that died mid-run
                self._prune()
                try:
                    self.box.create(self.name)
                except VmError:
                    self._forget(self.name)  # docker can make a box it then cannot start
                    raise
                finally:
                    _PENDING.pop(self.name, None)
                self.made = True
            ssh = self.box.ssh(self.name)
        except VmError as exc:
            raise BoxFault(f'the setup VM could not start: {exc}') from None
        self.vm = VmMachine(checkout, ssh=ssh, env=env, via=self.box.prefix, memory=self.memory)
        return self.vm

    @property
    def memory(self) -> tuple:
        """`(box GB, the most this worker gives a box, kind)`: what the agent and the person
        are told about memory."""
        gb = self.box.size.memory_gb
        return gb, getattr(self.box, 'most_gb', 0) or gb, self.box.KIND

    def finish(self, *, verified: bool) -> str:
        """Save the VM as the project's template when `verified`, then delete it. Returns the
        template's name, or '' when none was saved. Never raises: the run's answer stands."""
        _PENDING.pop(self.name, None)
        if not self.made:
            return ''
        saved = ''
        try:
            if not verified and self.vm and self.vm.oom and getattr(self.box, 'learned', False):
                # Sized from the last setup's peak and that was not enough: the next is sized
                # from the worker again.
                for old in self.box.names(template_prefix(self.project_id)):
                    self.box.forget_peak(old)
            if verified:
                olds = self.box.names(template_prefix(self.project_id))
                order = self._save_order(olds)
                if order == 'skip':
                    log.warning('setup VM %s was not saved as a template: not enough disk, so '
                                'the last template stays', self.name)  # fmt: skip
                else:
                    if order == 'clear':
                        for old in olds:
                            self._forget(old)
                    self.box.save(self.name, self.template)
                    saved = self.template
                    for old in olds:  # after a save that had room for both: kept until now
                        self._forget(old)
        except VmError as exc:
            log.warning('setup VM %s was not saved as a template: %s', self.name, exc)
        self._forget(self.name)
        return saved

    def _save_order(self, olds: list) -> str:
        """How to save with the disk there is. A save needs room for a second copy of the box;
        the old template beside it filled a 77 GB worker, and deleting the old one first lost
        both when the save still did not fit (2026-12-18). So: 'save' then delete the old when
        both fit; 'clear' the old first when only that makes room; 'skip' when even that is not
        enough, keeping the old template. A disk that cannot be read: 'clear', as before."""
        try:
            need, free = self.box.room(self.name)
            old = sum(self.box.size_mb(o) for o in olds)
        except Exception as exc:  # noqa: BLE001 -- finish never raises; unread is 'clear'
            log.warning('the disk for saving %s could not be read: %s', self.name, exc)
            return 'clear'
        if free >= need:
            return 'save'
        return 'clear' if free + old >= need else 'skip'

    def _prune(self) -> None:
        """Delete this project's setup boxes that are not running: left by a run that failed.
        The server runs one setup per project at a time, but a worker that lost its lease may
        still be running the last one, so a running box is left alone."""
        try:
            stale = self.box.idle(f'{SETUP_PREFIX}p{_slug(self.project_id)}-w')
        except VmError as exc:
            log.warning('old setup VMs could not be listed: %s', exc)
            return
        for name in stale:
            self._forget(name)

    def _forget(self, name: str) -> None:
        try:
            if name in self.box.names(name):
                self.box.delete(name)
        except VmError as exc:
            log.warning('VM %s could not be deleted: %s', name, exc)


def from_env(*, project_id, work_id) -> SetupVm | None:
    """This run's box, or None when the machine cannot run one (setup then uses the cage)."""
    prefix = shlex.split(os.environ.get(HOST_ENV, '').strip())
    with _SIZING:
        facts = probe(prefix)
        held = sum(_PENDING.values())
        backend = choose(facts, prefix=prefix, project_id=project_id, held=held)
        if not backend:
            return None
        setup = SetupVm(backend, project_id=project_id, work_id=work_id)
        _PENDING[setup.name] = backend.size.memory_gb * GIB
    return setup
