"""Servers Varic RUNS for a connection, rather than dials (`base.py` says why and how).

ONE FILE PER SERVER: `<id>.py` exposing `HOSTED`, found by `registry.py`'s scan. A row is
hosted when `public_config.hosted` names a registered id and its `integration` is that same
id (`credentials_core.sources.hosted_id`); the resolver emits it as `transport: 'hosted'`,
and `launch_for` is the ONLY place a command is built for it.
"""

from .base import CAP, Hosted, HostedNotInstalled, HostedRefused, Launch, Spec
from .registry import hosted, hosted_for, hosted_ids

__all__ = [
    'CAP',
    'Hosted',
    'HostedNotInstalled',
    'HostedRefused',
    'Launch',
    'Spec',
    'hosted',
    'hosted_for',
    'hosted_ids',
    'launch_for',
    'writes',
]

UNKNOWN = '{id} is not a server Varic runs'


class _Unknown(Hosted):
    """What `launch_for` hands back for an id nobody registered: it refuses at start."""

    def __init__(self, hosted_id):
        self.name = hosted_id

    def spawn(self, source, launch):
        raise HostedRefused(UNKNOWN.format(id=self.name))


def launch_for(source) -> Launch:
    """The `Launch` for a resolved hosted source. Never raises: every refusal is `start()`'s,
    so it lands on the run as this source's reason."""
    hosted_id = str(source.get('hosted') or '')
    return Launch(hosted_for(hosted_id) or _Unknown(hosted_id), source)


def writes(source, args) -> str:
    """'' when a call with these arguments only reads, else the sentence saying what it writes
    — for a door that routes such a call elsewhere (an agent's `source_change`)."""
    provider = hosted_for(str(source.get('hosted') or ''))
    found = getattr(provider, 'vet', None) and provider.vet(args, False, True)
    return found or ''
