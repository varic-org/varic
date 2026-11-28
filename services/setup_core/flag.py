"""The setup cage's switches, read in ONE place so both planes agree.

Django (`devtools/setup_flag.py`) advertises whether a capture can be served and refuses one
when it cannot; the orchestrator (`orchestrator/setup_cage.py`) constructs the container.
Both read the constants below. Before this module Django reached into `orchestrator` for
the answer, and `orchestrator` is not in the backend image -- so `/api/devtools/me/` raised
`ModuleNotFoundError` for every user on a real box.

**Default ON.** varic is open source and a self-hoster's setups run on hardware they own,
against their own repositories: the cage is what they installed varic for, so an absent
variable means enabled. The hosted deployment (varic.ai) sets it to `0` explicitly -- each
cloud setup leaves ~2 GB of node_modules and image layers idling on the box per repository,
and customer code beside production data is a co-location the 2026-09-16 council refused for
that deployment. `docs/SETUP_CAGE.md` is the whole story.

Every reader takes an optional `env` mapping so a test can pin a value without touching the
process environment. Nothing caches: the answer is a dict lookup, and a cached answer would
survive a deploy that changed it.
"""

from __future__ import annotations

import os

#: On or off. Absent ⇒ on. `0`/`false`/`no`/`off` (any case) ⇒ off. Anything else ⇒ on.
ENABLED_ENV = 'VARIC_SETUP_CAGE_ENABLED'
#: The container CLI: `podman` (default, rootless) or `docker`.
RUNTIME_ENV = 'VARIC_SETUP_CAGE_RUNTIME'
#: The OCI runtime handed to `--runtime`. Empty ⇒ the CLI's own default (crun/runc);
#: `runsc` on a box with gVisor installed.
OCI_RUNTIME_ENV = 'VARIC_SETUP_CAGE_OCI_RUNTIME'
#: The container network. Empty ⇒ the CLI's default network with ordinary egress. Set to an
#: `--internal` network fronted by the allowlist proxy (`varic-cage-egress` on the production server),
#: and `--dns=none` rides with it so the container cannot resolve its way around the proxy.
NETWORK_ENV = 'VARIC_SETUP_CAGE_NETWORK'
#: Where the container's HTTP(S)_PROXY points when `NETWORK_ENV` is set, e.g.
#: `http://10.89.0.10:8118`. Meaningless without a network that routes only to it.
PROXY_ENV = 'VARIC_SETUP_CAGE_PROXY'

_OFF = frozenset({'0', 'false', 'no', 'off'})


def cage_enabled(env=None) -> bool:
    """Whether THIS deployment may start a setup container."""
    raw = (env if env is not None else os.environ).get(ENABLED_ENV)
    if raw is None:
        return True
    return raw.strip().lower() not in _OFF


def runtime(env=None) -> str:
    return (env if env is not None else os.environ).get(RUNTIME_ENV) or 'podman'


def oci_runtime(env=None) -> str:
    return ((env if env is not None else os.environ).get(OCI_RUNTIME_ENV) or '').strip()


def network(env=None) -> str:
    return ((env if env is not None else os.environ).get(NETWORK_ENV) or '').strip()


def proxy(env=None) -> str:
    return ((env if env is not None else os.environ).get(PROXY_ENV) or '').strip()
