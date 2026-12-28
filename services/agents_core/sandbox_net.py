"""The networks agent sandboxes run on: one per run, holding that run's sandbox and the relay.

What keeps a sandbox off the computer it runs on, and off every other sandbox there."""

import re
import secrets
import subprocess

ISOLATED = 'com.docker.network.bridge.gateway_mode_ipv4=isolated'
MIN_DOCKER = 28
LABEL = 'varic.agent.network'
#: The networks of this process's runs, by the relay each is joined to.
OPEN = {}


class TooOld(RuntimeError):
    """This Docker cannot isolate a network."""


class NoRoom(RuntimeError):
    """The container runtime would not make another network."""


def create_argv(rt, network, server_version, label=''):
    """The `network create` argv, or None when this Docker cannot isolate the network.

    An internal network alone gives the computer an address on it, where any service listening
    on every address answers a sandbox. `server_version` is only asked for on Docker, and asked
    first because some releases before 28 ignore the option without a word."""
    argv = [rt.bin, 'network', 'create', '--internal']
    if rt.name == 'docker':
        major = re.match(r'\d+', server_version())
        if not major or int(major[0]) < MIN_DOCKER:
            return None
        argv += ['-o', ISOLATED]
    return [*argv, *(['--label', f'{LABEL}={label}'] if label else []), network]


def _join(rt, run, network, relay, alias):
    return run(
        [rt.bin, 'network', 'connect', '--alias', alias, network, relay], capture_output=True
    )


def open_run(rt, run, base, relay, alias):
    """A new network for one run, with the relay on it. `run` is `sandbox._run`."""
    version = [rt.bin, 'version', '--format', '{{.Server.Version}}']
    network = f'{base}-{secrets.token_hex(4)}'
    argv = create_argv(
        rt, network, lambda: run(version, capture_output=True, text=True).stdout, base
    )
    if not argv:
        raise TooOld
    made = run(argv, capture_output=True, text=True)
    if made.returncode:
        raise NoRoom((made.stderr or '').strip()[-300:])
    OPEN.setdefault(relay, set()).add(network)
    if _join(rt, run, network, relay, alias).returncode:
        close_run(rt, run, network, relay)
        raise NoRoom('the relay could not join it')
    return network


def rejoin(rt, run, relay, alias):
    """Put a relay that was started again back on the networks of the runs still going."""
    for network in OPEN.get(relay, ()):
        _join(rt, run, network, relay, alias)


def close_run(rt, run, network, relay):
    """Remove a run's network once its sandbox is gone. One this process did not open is left."""
    if network not in OPEN.get(relay, ()):
        return
    OPEN[relay].discard(network)
    try:
        run(
            [rt.bin, 'network', 'disconnect', '-f', network, relay], capture_output=True, timeout=30
        )
        run([rt.bin, 'network', 'rm', network], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass  # `sweep` takes it when the next relay starts


def sweep(rt, run, base, relay):
    """Remove the networks a process that ended without closing its runs left behind, and the
    one (`base`) every run shared before each had its own. A network in use refuses removal."""
    listed = run(
        [rt.bin, 'network', 'ls', '--filter', f'label={LABEL}={base}', '--format', '{{.Name}}'],
        capture_output=True, text=True,
    ).stdout  # fmt: skip
    for network in {base, *(listed or '').split()} - OPEN.get(relay, set()):
        run([rt.bin, 'network', 'rm', network], capture_output=True)
