"""The project's own server as a ticket or scan run reaches it (`RunnerCredentialsOut.endpoint`).

`base_url` is the base pi dials on the wire the connect found (`urlguard.agent_url`, the one
helper the agent check and `agents_core.login.endpoint` use too), judged for the plane the
project runs on (`vendor_route.target`). Under a box it is Varic's relay instead and `token` the
unit's job token: the box never learns the server's address or key (R435).
"""

from credentials_core.urlguard import agent_url
from llm_core import budget
from llm_core.providers.base import VendorRefused

from . import local_box, vendor_route
from .model_catalog_gen import ENDPOINT_PREFIX


def _models(project) -> list:
    from . import api

    cfg = api._harness_config(project) or {}
    named = [
        cfg.get('worker_model'),
        cfg.get('review_model'),
        *(cfg.get('agent_models') or {}).values(),
    ]
    named.append(api._scan_agent_models(project).get('auditor'))
    return sorted({m for m in named if m and m.startswith(ENDPOINT_PREFIX)})


#: A run reaches ONE server (one address, key and wire); a harness naming models on two can't run.
SPLIT = (
    'This project’s AI names models on two different servers (yours and the team’s). A run '
    'reaches one server: pick its models from one of them in Settings › AI.'
)


def for_runner(project, relay: tuple | None = None, *, own_only: bool = False) -> dict:
    """`{base_url, token, wire, windows, execution_mode}`, or {} when the project's AI names no model on a
    server, none is stored, or this plane may not dial it. `relay` is `(url, job token)`. Each
    model is resolved to the server that serves it; models on two servers are refused (`SPLIT`).
    `own_only` (hosted, no box unit): {} unless every model runs on the project's OWN server --
    a workspace's server is the team's there, and a team key never leaves the server."""
    from ninja.errors import HttpError

    from .credresolve import own_server, pick_server, servers_for

    models = _models(project)
    listed = [s for s, _ in servers_for(project)]
    servers = [pick_server(listed, m) for m in models]
    if not models or not all(s.get('base_url') for s in servers):
        return {}
    if own_only and any(s != own_server(project) for s in servers):
        return {}
    if len({s['base_url'] for s in servers}) > 1:
        raise HttpError(409, SPLIT)
    try:
        # D2 is the credential gate's (`_endpoint_ready`); the model picks the server.
        base, token = vendor_route.target(project, 'endpoint', model=models[0], gated=False)
    except VendorRefused:
        return {}
    compat = servers[0].get('compat')
    wire = budget.facts_for(models[0], compat)['wire']
    if relay is not None:
        base, token = relay
    windows = {m[len(ENDPOINT_PREFIX) :]: budget.window_for(m, compat) for m in models}
    return {
        'base_url': agent_url(base, wire)[0],
        'token': token,
        'wire': wire,
        'windows': {m: w for m, w in windows.items() if w},
        # The plane the runner judges the address on (a cloud project may not dial a LAN).
        'execution_mode': local_box.dial_plane(project),
    }
