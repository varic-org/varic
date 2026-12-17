"""One setup's own box: made fresh, saved as the project's template once verified, then gone.

Nothing to switch on: `choose` looks at the machine and picks the strongest box it can run.
  - a Mac, or Linux with /dev/kvm, and Lima: a VM (`vm_template.Lima`);
  - Linux with Docker's `sysbox-runc` runtime: a system container (`vm_sysbox.Sysbox`);
  - otherwise, or under 16 GB of memory (15 GiB as reported): no box, and setup runs in the cage as before.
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
#: What the machine is, in one shell line that runs the same here or over ssh.
PROBE = r"""echo os=$(uname -s)
[ -r /dev/kvm ] && [ -w /dev/kvm ] && echo kvm=1
for p in "$(command -v limactl)" "$HOME/.varic/lima/bin/limactl" /opt/varic-host/lima/bin/limactl \
  /opt/homebrew/bin/limactl /usr/local/bin/limactl; do [ -x "$p" ] && { echo lima=$p; break; }; done
command -v docker >/dev/null 2>&1 && echo runtimes=$(docker info --format \
  '{{range $k, $v := .Runtimes}}{{$k}},{{end}}' 2>/dev/null)
echo mem=$(sysctl -n hw.memsize 2>/dev/null || awk '/MemTotal/ {print $2 * 1024}' /proc/meminfo)"""


def probe(prefix=()) -> dict:
    argv = ['sh', '-c', PROBE]
    if prefix:
        argv = [*prefix, shlex.join(argv)]
    try:
        out = subprocess.run(argv, capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    return dict(ln.split('=', 1) for ln in out.splitlines() if '=' in ln)


def choose(facts: dict, *, prefix=()):
    """The box backend this machine can run, or None (the cage)."""
    from setup_engine.vm_sysbox import RUNTIME, Sysbox

    try:
        mem = int(facts.get('mem') or 0)
    except ValueError:
        mem = 0
    if mem < MIN_MEMORY:
        return None
    memory_gb = 12 if mem >= 23 * GIB else 8
    mac = facts.get('os') == 'Darwin'
    lima = facts.get('lima', '')
    if lima and (mac or facts.get('kvm')):
        return Lima(limactl=lima, prefix=prefix, size=Size(memory_gb=memory_gb))
    if RUNTIME in (facts.get('runtimes') or '').split(','):
        return Sysbox(prefix=prefix, memory_gb=memory_gb)
    return None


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
                self.made = True
            ssh = self.box.ssh(self.name)
        except VmError as exc:
            raise BoxFault(f'the setup VM could not start: {exc}') from None
        return VmMachine(checkout, ssh=ssh, env=env, via=self.box.prefix)

    def finish(self, *, verified: bool) -> str:
        """Save the VM as the project's template when `verified`, then delete it. Returns the
        template's name, or '' when none was saved. Never raises: the run's answer stands."""
        if not self.made:
            return ''
        saved = ''
        try:
            if verified:
                self._forget(self.template)
                self.box.save(self.name, self.template)
                saved = self.template
                for old in self.box.names(template_prefix(self.project_id)):
                    if old != saved:
                        self._forget(old)
        except VmError as exc:
            log.warning('setup VM %s was not saved as a template: %s', self.name, exc)
        self._forget(self.name)
        return saved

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
    backend = choose(probe(prefix), prefix=prefix)
    return SetupVm(backend, project_id=project_id, work_id=work_id) if backend else None
