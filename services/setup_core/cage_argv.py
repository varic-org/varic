"""The `podman run` hardening both cages share, as argv fragments.

Two containers are built in this repository: the preview cage (`devtools/cage/podman.py`,
two phases, untrusted code) and the setup cage (`orchestrator/setup_cage.py`, a customer's own
repository). They used to describe the same hardening in two places, and the second place
emitted none of it -- its docstrings promised `--cap-drop=ALL`, a read-only root and gVisor
while the argv carried `--memory`, `--cpus` and `no-new-privileges` and nothing else. One
function each, imported by both, so the promise and the argv cannot drift again.

Stdlib only, like everything in `setup_core` (`tests/test_oneway.py`): the orchestrator ships
in the desktop app and cannot import the backend, and the backend image does not carry the
orchestrator.
"""

from __future__ import annotations

#: OCI runtimes that mean "the CLI's own default". `--runtime` is emitted only for another
#: value: the podman-remote client used by `podman machine` rejects the flag outright, and
#: on a box with no gVisor the configured default is the right answer.
DEFAULT_OCI_RUNTIMES = frozenset({'', 'default', 'crun', 'runc'})

#: What a container must never reach through the proxy: its own loopback.
NO_PROXY = 'localhost,127.0.0.1,::1'


def hardening_args(*, pids: int, mem_mb: int, cpus, tmp_mb: int) -> list:
    """The flags that make a container a cage rather than a process.

    * `--cap-drop=ALL` -- no raw sockets, no mknod, no ptrace of the host.
    * `--security-opt=no-new-privileges` -- a setuid binary cannot regain what was dropped.
    * `--read-only` -- nothing persists into the image; writable paths are explicit mounts.
    * `--tmpfs /tmp` -- size-capped, so a runaway cannot fill the box through the container.
    * `--pids-limit`, `--memory` with swap OFF (`--memory-swap` equal to `--memory`, so an
      overrun OOMs the container rather than swapping the box), `--cpus`.

    Rootless user-namespace remapping is podman's default and is not a flag. Devices are
    absent because `--device` is never passed.
    """
    return [
        '--cap-drop=ALL',
        '--security-opt=no-new-privileges',
        '--read-only',
        '--tmpfs',
        f'/tmp:rw,size={tmp_mb}m,mode=1777',
        '--pids-limit',
        str(pids),
        '--memory',
        f'{mem_mb}m',
        '--memory-swap',
        f'{mem_mb}m',
        '--cpus',
        str(cpus),
    ]


def oci_runtime_args(runtime: str) -> list:
    """`--runtime <name>` for a non-default OCI runtime (gVisor's `runsc`), else nothing."""
    if (runtime or '').strip() in DEFAULT_OCI_RUNTIMES:
        return []
    return ['--runtime', runtime.strip()]


def egress_args(network: str) -> list:
    """Attach to an egress-controlled network, with the container's own DNS switched off.

    The network is the wall: an `--internal` podman network whose only reachable address is
    the allowlist proxy. `--dns=none` makes the container unable to resolve anything itself,
    so it cannot route around the proxy even if a script rewrites HTTP_PROXY. Empty means the
    CLI's default network, with whatever egress the box allows.
    """
    if not (network or '').strip():
        return []
    return ['--network', network.strip(), '--dns=none']


def proxy_env(proxy: str) -> dict:
    """The HINT that points package managers at the proxy. Not the boundary -- `egress_args` is.

    Untrusted install scripts can and do override these; what they cannot do is grow a route.
    `NO_PROXY` keeps the container's own loopback off the proxy, or a dev server's health
    check would be sent out through it.
    """
    if not (proxy or '').strip():
        return {}
    p = proxy.strip()
    return {
        'HTTP_PROXY': p,
        'HTTPS_PROXY': p,
        'NPM_CONFIG_PROXY': p,
        'NPM_CONFIG_HTTPS_PROXY': p,
        'NO_PROXY': NO_PROXY,
    }
