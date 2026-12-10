"""The fill container: where a box installs a runtime into its store (plan §1.2).

Never the cage and never the host. Not the cage, because the cage runs the repository's own
code and a store it could write is one project's postinstall trojaning the next project's
`node`. Not the host, because a compiled Ruby or Python must link the IMAGE's libc, and an
upstream tarball that turns out hostile lands in a container holding only the store and one
scratch folder. Same image as the cage, same hardening, same network and egress wall, and the
store at the same path (`/opt/varic/runtimes`) the cage later mounts it at read-only -- compiled
runtimes bake their prefix in. These three mounts are the only ones it ever gets.
"""

from __future__ import annotations

from setup_core import cage_argv

STORE = '/opt/varic/runtimes'
MISE = '/opt/varic/mise'
BUILD = '/build'
#: A fill unpacks and compiles: GBs of scratch live in BUILD on disk, never in RAM.
MEMORY_MB = 4096
CPUS = '2'
PIDS = 1024
TMP_MB = 512


def fill_argv(
    rt_bin: str,
    *,
    image: str,
    store_dir: str,
    mise_bin: str,
    build: str,
    env: dict,
    argv: list,
    user: str = '',
    network: str = '',
    proxy: str = '',
    oci_runtime: str = '',
) -> list:
    """`argv` run once in a throwaway fill container. `env` values are Varic's own settings
    (paths and switches, never a secret), so they go on the command line as `K=V`."""
    out = [
        rt_bin, 'run', '--rm',
        *cage_argv.hardening_args(pids=PIDS, mem_mb=MEMORY_MB, cpus=CPUS, tmp_mb=TMP_MB),
        *cage_argv.oci_runtime_args(oci_runtime),
        '--volume', f'{store_dir}:{STORE}:rw',
        '--volume', f'{mise_bin}:{MISE}:ro',
        '--volume', f'{build}:{BUILD}:rw',
        '--workdir', f'{BUILD}/neutral',
    ]  # fmt: skip
    if user:
        out += ['--user', user]
    out += _network(rt_bin, network, proxy)
    for key in sorted(env):
        out += ['--env', f'{key}={env[key]}']
    # The image's own entrypoint (node's docker-entrypoint.sh) is not ours to run.
    return [*out, '--entrypoint', argv[0], image, *argv[1:]]


def probe_argv(rt_bin: str, *, image: str, script: str, user: str = '', network: str = '',
               oci_runtime: str = '') -> list:  # fmt: skip
    """What the image itself carries (`node -v`), asked of a throwaway container with no mount."""
    out = [
        rt_bin, 'run', '--rm',
        *cage_argv.hardening_args(pids=64, mem_mb=512, cpus='1', tmp_mb=64),
        *cage_argv.oci_runtime_args(oci_runtime),
    ]  # fmt: skip
    if user:
        out += ['--user', user]
    out += _network(rt_bin, network, '')
    return [*out, '--entrypoint', 'sh', image, '-c', script]


def _network(rt_bin: str, network: str, proxy: str) -> list:
    out = [t for t in cage_argv.egress_args(network) if t != '--dns=none' or rt_bin == 'podman']
    if network:
        for key, value in sorted(cage_argv.proxy_env(proxy).items()):
            out += ['--env', f'{key}={value}']
    return out


def runtime_mount(store_dir: str) -> tuple:
    """The cage's view of the store: read-only, at the path the fill used."""
    return (store_dir, STORE, 'ro')
