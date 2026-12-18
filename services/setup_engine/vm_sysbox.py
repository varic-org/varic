"""Setup boxes on a Linux server with no KVM: system containers under Sysbox, Docker inside.

Most cloud servers (Ubuntu, no nested virtualisation) cannot run a VM at a usable speed. Sysbox
(`sysbox-runc`, installed by install_host_agent.sh) runs a container that behaves like a small
VM: its own Docker daemon, root inside mapped to an unprivileged user outside, its own network
namespace. It has the same surface as `vm_template.Lima`, so `vm_run.SetupVm` drives either:
`create`, `ssh` (here `docker exec`), `save` (`docker commit`), `names`, `idle`, `delete`.

**Measured on Ubuntu 24.04 with no /dev/kvm, Sysbox 0.7.2, 2026-12-17:** inner Docker ready
in 1 s; the egress table blocks the outer gateway, LAN and metadata from the box and from its
inner containers, with public internet and DNS open; `docker commit` (6 s) keeps the inner
images and volumes, so a copy had the setup's database row 1 s after start.

Isolation is a container's, not a VM's: the kernel is shared. The firewall is applied again
after every start (`guard`), because a commit does not carry kernel state.
"""

from __future__ import annotations

import logging
import shlex
import subprocess
import time

from setup_engine.vm_template import EGRESS_SH, Size, VmError, _mb

log = logging.getLogger(__name__)

RUNTIME = 'sysbox-runc'
#: Varic's own box image, built on the worker from this text the first time (~30 s): Ubuntu LTS
#: with Docker, Compose, nftables and sudo, both architectures. `dockerd` is its init. python3
#: runs the end-check's sign-in inside the box (`predicates_login_box`); without it the check
#: falls back to the login page and a setup can never be verified (found 2026-12-17).
IMAGE = 'varic-boximage:2'
DOCKERFILE = """FROM ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \\
    docker.io docker-compose-v2 docker-buildx nftables sudo ca-certificates curl git tar gzip \\
    procps iproute2 python3 && apt-get clean && rm -rf /var/lib/apt/lists/*
CMD ["dockerd"]
"""
#: Templates are images; this tag keeps a template's name a plain name.
TAG = ':latest'
#: No locked-memory cap, so services inside the box can use `memlock: -1`.
MEMLOCK = '--ulimit=memlock=-1:-1'
#: On a template: the most memory its setup held at once, in MB, from the box's own cgroup (a
#: Sysbox box has its own cgroup namespace, so its root is the box; kernel 5.19+).
PEAK_LABEL = 'varic.peak_mb'
PEAK_SH = 'cat /sys/fs/cgroup/memory.peak 2>/dev/null || :'


#: MB the box holds (its own disk and its inner Docker's), then MB free on the disk under it.
ROOM_SH = (
    "du -sxm / /var/lib/docker 2>/dev/null | awk '{s+=$1} END {print s+0}'; "
    "df -Pm /var/lib/docker | awk 'NR==2 {print $4}'"
)


class Sysbox:
    KIND = 'sysbox'

    def __init__(self, *, docker: str = 'docker', prefix=(), size: Size | None = None):
        self.docker = docker
        self.prefix = list(prefix)
        self.size = size or Size()

    def _argv(self, args) -> list:
        argv = [self.docker, *args]
        return [*self.prefix, shlex.join(argv)] if self.prefix else argv

    def _run(self, *args: str, stdin: str | None = None, timeout: float = 600, ok=(0,)) -> str:
        try:
            # No input means none: never the worker's own stdin.
            done = subprocess.run(self._argv(args), input=stdin or '', capture_output=True,
                                  text=True, timeout=timeout)  # fmt: skip
        except (OSError, subprocess.SubprocessError) as exc:
            raise VmError(f'docker {args[0]} did not run: {exc}') from None
        if done.returncode not in ok:
            raise VmError(f'docker {args[0]} failed: {(done.stderr or done.stdout).strip()[-400:]}')
        return done.stdout

    # -- reading --------------------------------------------------------------------------
    def names(self, prefix: str) -> list[str]:
        """Boxes (containers) and templates (images) whose name starts with `prefix`."""
        boxes = self._run('ps', '-a', '--format', '{{.Names}}', timeout=60).split()
        images = self._run('images', '--format', '{{.Repository}}', timeout=60).split()
        return sorted({n for n in boxes + images if n.startswith(prefix)})

    def idle(self, prefix: str) -> list[str]:
        """Boxes whose name starts with `prefix` that are not running: made but never started
        (`docker run` failed), or ended."""
        rows = self._run('ps', '-a', '--format', '{{.Names}} {{.State}}', timeout=60).splitlines()
        return sorted(
            n for n, _, state in (r.partition(' ') for r in rows)
            if n.startswith(prefix) and state in ('created', 'exited', 'dead')
        )  # fmt: skip

    # -- lifecycle ------------------------------------------------------------------------
    def _image(self) -> None:
        if self._run('images', '-q', IMAGE, timeout=60).strip():
            return
        self._run('build', '-q', '-t', IMAGE, '-', stdin=DOCKERFILE, timeout=1200)
        repo = IMAGE.split(':')[0]
        for tag in self._run('images', repo, '--format', '{{.Tag}}', timeout=60).split():
            if f'{repo}:{tag}' != IMAGE:  # an older Varic's image: ~800 MB each
                self._run('rmi', f'{repo}:{tag}', timeout=300, ok=(0, 1))

    def create(self, name: str, image: str = '') -> None:
        """A running box from Varic's image (or a template), Docker up inside, egress closed."""
        if not image:
            self._image()
        self._run(
            'run', '-d', '--init', f'--runtime={RUNTIME}', '--name', name, '--hostname', name,
            f'--memory={self.size.memory_gb}g', f'--cpus={self.size.cpus}', MEMLOCK,
            image or IMAGE,
            timeout=300,
        )  # fmt: skip
        try:
            self._ready(name)
            self.guard(name)
        except VmError:
            self.delete(name)
            raise

    def _ready(self, name: str, wait_s: float = 120) -> None:
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            try:
                self._run('exec', name, 'docker', 'info', timeout=30)
                return
            except VmError:
                time.sleep(1)
        raise VmError(f'Docker inside {name} did not start in {int(wait_s)} s')

    def guard(self, name: str) -> None:
        self._run('exec', '-i', name, 'sh', '-s', stdin=EGRESS_SH, timeout=120)

    def save(self, vm: str, template: str) -> None:
        """Stop the verified box and keep it, inner images and volumes too, as `template`,
        labelled with the most memory the setup used."""
        try:
            peak = _mb(self._run('exec', vm, 'sh', '-c', PEAK_SH, timeout=60))
        except VmError as exc:
            log.warning('%s', exc)
            peak = 0
        self._run('stop', vm, timeout=300)
        label = ['--change', f'LABEL {PEAK_LABEL}={peak}'] if peak else []
        self._run('commit', *label, vm, template + TAG, timeout=1800)

    def room(self, vm: str) -> tuple[int, int]:
        """(MB a save of `vm` needs, MB free where it goes). The box's inner Docker data sits
        on the worker's own disk, so the box's `df` is the worker's; a commit copies that data
        once more and writes the layer, so twice what the box holds, plus 2 GB."""
        out = self._run('exec', vm, 'sh', '-c', ROOM_SH, timeout=300).split()
        used, free = int(out[0]), int(out[1])
        return 2 * used + 2048, free

    def size_mb(self, template: str) -> int:
        out = self._run('image', 'inspect', '--format', '{{.Size}}', template + TAG, timeout=60)
        return int(out.strip() or 0) >> 20

    def peak_mb(self, prefix: str) -> int:
        """The recorded peak of the template whose name starts with `prefix`, 0 with none."""
        images = self._run('images', '--format', '{{.Repository}}', timeout=60).split()
        for name in sorted(n for n in images if n.startswith(prefix)):
            fmt = f'{{{{index .Config.Labels "{PEAK_LABEL}"}}}}'
            out = self._run('image', 'inspect', '--format', fmt, name + TAG, timeout=60)
            return _mb(out, scale=1)
        return 0

    def forget_peak(self, template: str) -> None:
        """Clear a template's peak (a box sized from it ran out of memory): a new image with the
        label emptied, layers shared, under the same name."""
        ref = template + TAG
        self._run('build', '-q', '-t', ref, '-', stdin=f'FROM {ref}\nLABEL {PEAK_LABEL}=""\n',
                  timeout=300)  # fmt: skip

    def copy(self, template: str, name: str) -> None:
        self.create(name, image=template + TAG)

    def delete(self, name: str) -> None:
        """A box or a template, whichever `name` is (both is not possible: names differ)."""
        if name in self._run('ps', '-a', '--format', '{{.Names}}', timeout=60).split():
            self._run('rm', '-f', '-v', name, timeout=300)
        else:
            self._run('rmi', name + TAG, timeout=300, ok=(0, 1))

    def ssh(self, name: str) -> list:
        """The argv `vm.VmMachine` runs a command line through: a shell inside the box."""
        return [self.docker, 'exec', '-i', name, 'sh', '-c']
