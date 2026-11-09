"""Which network a setup cage joins.

In a cage the classifier runs everything but privilege escalation, so the network around the
container is the wall between an install script and the box's neighbours: a cloud VM's
metadata service (169.254.169.254 hands out the VM's credentials) and the private ranges the
box can reach. `infra/scripts/install_host_agent.sh` creates `NAME` on a docker box (a bridge)
and `varic-cage-egress.service` keeps DOCKER-USER rules dropping that subnet's traffic to
link-local, RFC 1918 and CGNAT addresses, and INPUT rules dropping its traffic to the box
itself. The internet (npm, pip) and DNS stay reachable.

Order: the deployment's own `VARIC_SETUP_CAGE_NETWORK` (the allowlist-proxy network) wins;
otherwise `NAME` when this docker has it AND the guard's rules are in (`MARK`, written by the
guard once they are, removed before it rebuilds them); otherwise the runtime's default network,
which has no such rule -- rootless podman's slirp/pasta egress is not filterable from
DOCKER-USER, and `docs/SETUP_CAGE.md` says so. A cage on a network with no guard is told so
(`CageMachine.guarded`), and the classifier then asks before network clients and inline code as
it does on a laptop. The classifier's literal-IP ASK stays on in every case.

Read per container, never cached: an installer re-run that creates the network takes effect
on the next run without restarting the agent.
"""

from __future__ import annotations

import os
import subprocess

from setup_core import flag

#: Created by `install_host_agent.sh`; `varic_cage_egress.sh` reads its subnet from docker.
NAME = 'varic-setup-cage'
#: Written by `varic_cage_egress.sh` once its rules are in; absent while they are not.
MARK = '/run/varic-cage-egress.ok'


def network(rt) -> str:
    """The `--network` for a cage on runtime `rt`, or '' for the runtime's default. A name
    means the network is guarded; '' means it is not."""
    configured = flag.network()
    if configured or rt.bin != 'docker' or not os.path.exists(MARK):
        return configured
    try:
        found = subprocess.run(
            [rt.bin, 'network', 'inspect', NAME], capture_output=True, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return NAME if found.returncode == 0 else ''
