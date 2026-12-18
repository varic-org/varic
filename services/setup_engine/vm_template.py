"""VMs for setup, kept as templates and copied per task (docs/SETUP_VM_PLAN.md, steps 3-4).

A project's first setup runs in a fresh VM (`create`); once it is verified the VM is saved as
the project's template (`save`). Every later task -- a PR's real test, a debug session -- gets
a copy (`copy`): a copy-on-write clone that boots in seconds with the app's images, database
and runbook already in it, and is deleted afterwards (`delete`). Copies never share anything:
each is its own VM with its own disk, so two people testing at once cannot see each other's
data (proven with a database write, 2026-12-17).

This backend drives Lima (`limactl`), which uses Apple's Virtualization framework on a Mac
(APFS clones make a copy cost ~0 disk) and QEMU/KVM on Linux. `prefix` runs `limactl` on
another machine over ssh, for a worker that is not the VM host.

**Measured on an M5 Pro Mac, a large Django + Elasticsearch test repository:** clone 1 s, boot 6 s, compose up and
signed in at 33 s; two copies side by side at 40/41 s. Each copy needs the template's memory
(the test repo: 12 GB -- 8 GB ran out), which is what bounds how many run at once (`free_slots`).
"""

from __future__ import annotations

import json
import logging
import shlex
import subprocess
from dataclasses import dataclass

log = logging.getLogger(__name__)

#: An LTS image, never "latest": Ubuntu 26.04's kernel 7.0 crashes the JVM bundled with
#: Elasticsearch 8.1 (found in step 1), and real servers run LTS.
IMAGE = (
    'https://cloud-images.ubuntu.com/releases/noble/release/ubuntu-24.04-server-cloudimg-{arch}.img'
)
#: Nothing of the host is shared in, and no guest port is forwarded out: the VM is the wall.
NO_PORTS = '.portForwards=[{"guestIP":"0.0.0.0","proto":"any","ignore":true}]'
#: Applied as root right after every start (`guard`), never as a boot-time provision script:
#: loaded during boot it stalled Lima's readiness probe for 10 minutes, twice (2026-12-17).
#: Without it a VM reached the host's ssh, the tailnet and the LAN (measured); with it the VM
#: and its containers reach the public internet, DNS and each other, and no private or
#: metadata address. `vm.VmMachine` reads the table back: only a guarded VM runs inline code without asking.
EGRESS_TABLE = 'varic_egress'
EGRESS_SH = """#!/bin/sh
# Varic setup VM: no private or metadata address is reachable, from the VM or its containers.
# DNS to the VM's own resolver, Docker's bridges and the public internet stay open.
set -eu
# systemd-resolved's upstream on a VM; a container (`vm_sysbox`) lists its resolver in /etc.
DNS=$({ cat /run/systemd/resolve/resolv.conf 2>/dev/null || cat /etc/resolv.conf; } |
  awk '/^nameserver/ && $2 !~ /:/ {print $2; exit}')
DNSRULE=''
[ -n "$DNS" ] && DNSRULE="ip daddr $DNS meta l4proto { tcp, udp } th dport 53 accept"
nft -f - <<NFT
table inet varic_egress
delete table inet varic_egress
table inet varic_egress {
  set private4 { type ipv4_addr; flags interval; elements = { 10.0.0.0/8, 100.64.0.0/10, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16 } }
  chain to_out {
    type filter hook output priority 0; policy accept;
    ct state established,related accept
    tcp sport 22 accept
    oifname { "lo", "docker0" } accept
    oifname "br-*" accept
    $DNSRULE
    ip daddr @private4 drop
    ip6 daddr fc00::/7 drop
  }
  chain to_fwd {
    type filter hook forward priority 0; policy accept;
    ct state established,related accept
    oifname "docker0" accept
    oifname "br-*" accept
    $DNSRULE
    ip daddr @private4 drop
    ip6 daddr fc00::/7 drop
  }
}
NFT
"""
TEMPLATE_PREFIX = 'varic-tpl-'
COPY_PREFIX = 'varic-copy-'
#: The most a setup's processes held at once, in bytes (cgroup v2, kernel 5.19+). Docker's
#: containers sit under system.slice and the agent's commands under user.slice; their peaks
#: may fall at different times, so the sum is an upper bound.
PEAK_SH = (
    'cat /sys/fs/cgroup/system.slice/memory.peak /sys/fs/cgroup/user.slice/memory.peak '
    "2>/dev/null | awk '{s += $1} END {print s + 0}'"
)
#: Beside a template (its Lima folder): that peak in MB, read when the project's next box is sized.
PEAK_FILE = 'varic-peak-mb'


class VmError(RuntimeError):
    """limactl failed: the worker's fault, said with limactl's own words."""


@dataclass(frozen=True)
class Size:
    cpus: int = 4
    memory_gb: int = 12
    disk_gb: int = 60


class Lima:
    KIND = 'vm'

    def __init__(self, *, limactl: str = 'limactl', prefix=(), size: Size | None = None):
        self.limactl = limactl
        self.prefix = list(prefix)
        self.size = size or Size()

    def _run(self, *args: str, timeout: float = 600) -> str:
        argv = [self.limactl, *args, '--tty=false']
        if self.prefix:
            argv = [*self.prefix, shlex.join(argv)]
        try:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError) as exc:
            raise VmError(f'limactl {args[0]} did not run: {exc}') from None
        if done.returncode != 0:
            raise VmError(
                f'limactl {args[0]} failed: {(done.stderr or done.stdout).strip()[-400:]}'
            )
        return done.stdout

    # -- reading --------------------------------------------------------------------------
    def list(self) -> list[dict]:
        """Every instance as limactl reports it (`name`, `status`, `memory` in bytes, ...)."""
        out = self._run('list', '--json', timeout=60)
        return [json.loads(line) for line in out.splitlines() if line.strip()]

    def names(self, prefix: str) -> list[str]:
        return [i['name'] for i in self.list() if i.get('name', '').startswith(prefix)]

    def idle(self, prefix: str) -> list[str]:
        """VMs whose name starts with `prefix` that are not running (stopped or broken)."""
        return [
            i['name']
            for i in self.list()
            if i.get('name', '').startswith(prefix) and i.get('status') != 'Running'
        ]

    def running_copies(self) -> list[str]:
        return [
            i['name']
            for i in self.list()
            if i.get('name', '').startswith(COPY_PREFIX) and i.get('status') == 'Running'
        ]

    def free_slots(self, max_copies: int) -> int:
        """How many more copies may start now: the worker's own cap minus what runs."""
        return max(0, max_copies - len(self.running_copies()))

    # -- lifecycle ------------------------------------------------------------------------
    def create(self, name: str, size: Size | None = None) -> None:
        """A fresh VM with Docker, from an LTS image, with no shared folder or port."""
        # Both builds: Lima boots the one that matches the host it runs on.
        size = size or self.size
        image = json.dumps(
            [{'location': IMAGE.format(arch=a), 'arch': _lima_arch(a)} for a in ('arm64', 'amd64')]
        )
        self._run(
            'create', f'--name={name}', f'--cpus={size.cpus}', f'--memory={size.memory_gb}',
            f'--disk={size.disk_gb}', '--mount-none',
            '--set', f'{NO_PORTS} | .images={image}',
            'template:docker-rootful',
        )  # fmt: skip
        self.start(name)

    def start(self, name: str) -> None:
        """Boot `name`, then close its egress (`EGRESS_SH`): a VM never runs unguarded."""
        self._run('start', name, timeout=900)
        self.guard(name)

    def guard(self, name: str) -> None:
        self._sh([self.limactl, 'shell', '--workdir', '/', name, 'sudo', 'sh', '-c', EGRESS_SH],
                 f'closing the egress of {name}')  # fmt: skip

    def _sh(self, argv: list, what: str) -> str:
        """`argv` on the machine that runs Lima, not through limactl's own flags."""
        if self.prefix:
            argv = [*self.prefix, shlex.join(argv)]
        try:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.SubprocessError) as exc:
            raise VmError(f'{what} did not run: {exc}') from None
        if done.returncode != 0:
            raise VmError(f'{what} failed: {(done.stderr or done.stdout).strip()[-300:]}')
        return done.stdout

    def _dir(self, name: str) -> str:
        home = self._run('list', name, '--format', '{{.Dir}}', timeout=60).strip()
        if not home.startswith('/'):
            raise VmError(f'limactl gave no folder for {name} ({home!r})')
        return home

    def _peak(self, name: str) -> int:
        """The running VM's peak memory in MB, 0 when the kernel does not keep one."""
        try:
            return _mb(self._sh([self.limactl, 'shell', '--workdir', '/', name, 'sh', '-c',
                                 PEAK_SH], f'reading the memory of {name}'))  # fmt: skip
        except VmError as exc:
            log.warning('%s', exc)
            return 0

    def peak_mb(self, prefix: str) -> int:
        """The recorded peak of the template whose name starts with `prefix`, 0 with none."""
        for name in self.names(prefix):
            path = shlex.quote(f'{self._dir(name)}/{PEAK_FILE}')
            return _mb(self._sh(['sh', '-c', f'cat {path} 2>/dev/null || :'], 'reading a peak'),
                       scale=1)  # fmt: skip
        return 0

    def forget_peak(self, template: str) -> None:
        self._sh(['rm', '-f', f'{self._dir(template)}/{PEAK_FILE}'], 'forgetting a peak')

    def room(self, vm: str) -> tuple[int, int]:
        """(MB a save of `vm` needs, MB free where it goes): a clone copies the VM's folder
        once, plus 2 GB."""
        home = shlex.quote(self._dir(vm))
        out = self._sh(['sh', '-c', f"du -sm {home} | cut -f1; df -Pm {home} | awk 'NR==2 {{print $4}}'"],
                       'reading the disk').split()  # fmt: skip
        return int(out[0]) + 2048, int(out[1])

    def size_mb(self, template: str) -> int:
        home = shlex.quote(self._dir(template))
        return int(self._sh(['sh', '-c', f'du -sm {home} | cut -f1'], 'reading a size').split()[0])

    def stop(self, name: str) -> None:
        self._run('stop', name, timeout=300)

    def save(self, vm: str, template: str) -> None:
        """Stop the verified VM and keep its disk as `template` (a clone: `vm` may go), with
        the most memory the setup used beside it."""
        peak = self._peak(vm)
        self.stop(vm)
        self._run('clone', vm, template, timeout=900)
        if peak:
            try:
                path = shlex.quote(f'{self._dir(template)}/{PEAK_FILE}')
                self._sh(['sh', '-c', f'echo {peak} > {path}'], 'recording a peak')
            except VmError as exc:  # the template stands; its next box is sized as a first
                log.warning('%s', exc)

    def copy(self, template: str, name: str) -> None:
        """A running copy of `template`. The template must be stopped, as `save` leaves it."""
        if not name.startswith(COPY_PREFIX):
            raise ValueError(f'a copy is named {COPY_PREFIX}<something>, not {name!r}')
        self._run('clone', template, name, timeout=900)
        try:
            self.start(name)
        except VmError:
            self.delete(name)
            raise

    def delete(self, name: str) -> None:
        self._run('delete', '--force', name, timeout=300)

    def ssh(self, name: str) -> list:
        """The ssh argv into `name`, for `vm.VmMachine`, on the machine that runs Lima (run it
        through `prefix` when that is another machine: `VmMachine(via=...)`)."""
        return ['ssh', '-F', f'{self._dir(name)}/ssh.config', f'lima-{name}']


def _mb(out: str, *, scale: int = 1 << 20) -> int:
    """A number a box printed, in MB (`scale`: what one MB is in its unit); 0 when none."""
    try:
        return int(out.strip() or 0) // scale
    except ValueError:
        return 0


def _lima_arch(arch: str) -> str:
    return {'arm64': 'aarch64', 'amd64': 'x86_64'}.get(arch, arch)
