"""How an agent sandbox's network is created: what keeps a sandbox off the computer it runs on."""

import re

ISOLATED = 'com.docker.network.bridge.gateway_mode_ipv4=isolated'
MIN_DOCKER = 28


def create_argv(rt, network, server_version):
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
    return [*argv, network]
