"""`curl` honours `HTTPS_PROXY` from the environment, so an egress check needs
`--noproxy '*'`, a raw TCP connect and a bare DNS lookup.

Rootless podman with the cgroupfs manager accepts `--memory` and ignores it; rootful docker
enforces it. Only running a container shows which.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import uuid

from setup_engine import cage_net, container

PROBE_IMAGE = 'alpine:3'
PROBE_TIMEOUT_S = 300


def _run(argv, timeout=PROBE_TIMEOUT_S):
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f'{exc}'
    return done.returncode, (done.stdout or '') + (done.stderr or '')


def _tool_versions() -> dict:
    out = {}
    for tool, argv in (
        ('node', ['node', '--version']),
        ('python3', ['python3', '--version']),
        ('go', ['go', 'version']),
        ('java', ['java', '-version']),
    ):
        if shutil.which(tool) is None:
            out[tool] = 'absent'
            continue
        _rc, text = _run(argv, timeout=30)
        out[tool] = text.strip().splitlines()[0] if text.strip() else ''
    return out


def run(cfg, rt: container.Runtime | None = None) -> dict:
    rt = rt or container.detect()
    if rt is None:
        return {
            'ok': False,
            'runtime': '',
            'why': 'No container runtime. Install docker or podman; nothing can run without one.',
        }

    before = _tool_versions()
    workspace = tempfile.mkdtemp(prefix='varic-probe-', dir=_probe_dir(cfg))
    found = {'ok': True, 'runtime': rt.bin, 'runtime_version': rt.version, 'rootless': rt.rootless}
    found['setup_box'] = _setup_box()
    try:
        argv = container.run_argv(
            rt,
            image=PROBE_IMAGE,
            # Unique per run: the agent probes on start while the installer's `probe` phase
            # runs right after restarting it, and a fixed name made the second one fail.
            name=f'varic-probe-{uuid.uuid4().hex[:8]}',
            workspace=workspace,
            user=agent_user(rt),
            wall_s=60,
        )
        argv = [t for t in argv if t != '--detach']
        head = argv[: argv.index(PROBE_IMAGE)]
        # `run_argv` makes `sleep` the entrypoint (the cage idles, the agent execs in). The
        # probe runs its own script instead: left in, the script became `sleep sh -c …`,
        # every probe failed, and the box exited at start (code 3).
        if '--entrypoint' in head:
            at = head.index('--entrypoint')
            del head[at : at + 2]
        argv = head + [
            '--entrypoint',
            'sh',
            PROBE_IMAGE,
            '-c',
            'echo START; '
            '(touch /probe-root 2>/dev/null && echo ROOT_WRITABLE || echo ROOT_READONLY); '
            '(touch /tmp/probe && echo TMP_WRITABLE || echo TMP_READONLY); '
            '(touch "$HOME/probe" && echo HOME_WRITABLE || echo HOME_READONLY); '
            '(touch /work/app/probe && echo WORKSPACE_WRITABLE || echo WORKSPACE_READONLY); '
            '(cat /sys/fs/cgroup/memory.max 2>/dev/null || echo NO_MEMORY_MAX)',
        ]
        code, text = _run(argv)
        found['started'] = code == 0
        found['ok'] = code == 0
        if code != 0:
            found['why'] = f'A container would not start: {text.strip()[:300]}'
            return found
        found['read_only_root'] = 'ROOT_READONLY' in text
        found['tmpfs_writable'] = 'TMP_WRITABLE' in text and 'HOME_WRITABLE' in text
        found['workspace_writable'] = 'WORKSPACE_WRITABLE' in text
        found['cgroup_enforced'] = 'NO_MEMORY_MAX' not in text
        found['host_tools_before'] = before
        found['host_tools_after'] = _tool_versions()
        found['host_unchanged'] = found['host_tools_before'] == found['host_tools_after']
        found['workspace_reclaimable'] = _reclaimable(workspace)
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
    found['free_gb'] = _free_gb(cfg)
    found['egress_guard'] = bool(cage_net.network(rt))
    return found


def agent_user(rt: container.Runtime) -> str:
    """`<uid>:<gid>` for docker; empty for rootless podman, whose userns already maps the
    host user. MEASURED consequence of getting this wrong: rootful docker writes root-owned
    `node_modules` into the bind mount, the non-root agent cannot delete the worktree, and
    the next run cannot write into it."""
    if rt.rootless:
        return ''
    return f'{os.getuid()}:{os.getgid()}'


def _probe_dir(cfg) -> str:
    os.makedirs(cfg.workspace_root, exist_ok=True)
    return cfg.workspace_root


def _reclaimable(workspace: str) -> bool:
    written = os.path.join(workspace, 'probe')
    if not os.path.exists(written):
        return True
    try:
        os.unlink(written)
    except OSError:
        return False
    return True


def _free_gb(cfg) -> int:
    from . import config

    return config.free_gb(cfg.workspace_root)


def _setup_box() -> str:
    """What setup runs in here (`vm_run.choose`): a VM, a Sysbox container, or the cage."""
    from setup_engine import vm_run

    # What the worker can run, not what is free this minute: other setups' boxes left out.
    facts = {
        k: v for k, v in vm_run.probe().items() if k in ('os', 'kvm', 'lima', 'runtimes', 'mem')
    }
    box = vm_run.choose(facts)
    return {'Lima': 'vm (lima)', 'Sysbox': 'container with docker (sysbox)'}.get(
        type(box).__name__, 'cage (no VM or Sysbox here)'
    )
