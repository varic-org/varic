"""GET /workspaces/{id}/server-network/ (R797): what Settings › About shows a workspace admin --
the private-network allowlist and the public IPs IT allowlists. Read-only: the operator sets
both in each server's own config."""

from typing import Literal

from ninja import Schema


class Allowlist(Schema):
    set: bool
    #: `[{'cidr': str, 'except': [str]}]` (`private_reach.Policy.describe`): `except` is a
    #: keyword, so no field of a schema can carry the name.
    entries: list[dict]
    config_key: str


class AppServerIp(Schema):
    ip: str | None
    #: 'config': its VARIC_PUBLIC_IP; 'detected': asked a "what's my IP" service (public_ip.py).
    source: Literal['config', 'detected'] | None
    config_line: str


class WorkerIp(Schema):
    name: str
    ip: str | None
    source: Literal['observed', 'config'] | None
    seen_at: str | None
    #: R824: whether its VARIC_PRIVATE_ALLOW is the app server's; None until it has said.
    list_matches: bool | None
    config_line: str


class ServerNetworkOut(Schema):
    allowlist: Allowlist
    app_server: AppServerIp
    workers: list[WorkerIp]
