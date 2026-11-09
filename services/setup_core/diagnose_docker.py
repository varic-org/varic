"""Two docker failures named in plain words (R439 §5), beside `diagnose`'s own: the credential
helper that could not read the Keychain, and a compose file's fixed container name that another
container already has. Both say what NOT to do, because the obvious fix for each deletes or
breaks something that is not this run's.

Stdlib leaf.
"""

from __future__ import annotations

import json
import re

from setup_core import registry

#: Docker's credential helper failing, as the CLI reports it.
_KEYCHAIN = re.compile(r'error getting credentials|Keychain Error', re.I)


def _keychain() -> dict:
    """The docker login could not be read from the Keychain. Setup already pulls public images
    with no login, so this is their own login failing -- nothing a logout or a restart mends."""
    return {
        'cls': 'docker_keychain',
        'message': "Docker's credential helper could not read their login from the Keychain.",
        'action': (
            'do not log out of Docker, restart it or change its settings; stop retrying and '
            f'put "{registry.BLOCKED}" in blocked_by'
        ),
    }


#: A compose file's fixed `container_name` meeting a container that already has it.
_NAME_TAKEN = re.compile(r'container name "/?([^"]+)" is already in use', re.I)


def _also_taken(name: str, probe) -> list:
    """The other fixed names this project's compose file sets that a container already has,
    so they all move in one edit -- not one failed start at a time. [] when unreadable."""
    if probe is None:
        return []
    out = probe(['docker', 'compose', 'config', '--format', 'json']) or ''
    start = 0 if out.startswith('{') else out.find('\n{') + 1
    try:
        services = json.loads(out[start:])['services']
        fixed = [
            str(svc['container_name']) for svc in services.values() if svc.get('container_name')
        ]
    except (ValueError, KeyError, TypeError, AttributeError):
        return []
    there = set((probe(['docker', 'ps', '-a', '--format', '{{.Names}}']) or '').split())
    return [n for n in fixed if n in there and n != name][:12]


def _name_taken(output: str, probe=None) -> dict:
    """Another container holds the name this project's compose file fixes. It is not this
    run's to remove, and a different project name (`-p`) does not change a fixed name."""
    name = _NAME_TAKEN.search(output).group(1)
    also = _also_taken(name, probe)
    return {
        'cls': 'container_name_taken',
        'key': f'container_name_taken:{name}',
        'message': f'A container named {name} already exists on this machine.'
        + (f' Also taken: {", ".join(also)}.' if also else ''),
        'action': (
            "give this project's services their own `container_name` in a compose override "
            'file (docker-compose.override.yml), every taken one in the same edit, and bring '
            'it up again; do not remove or rename the other containers, and `-p` does not '
            'change a fixed name'
        ),
    }


def found(output: str, probe=None) -> dict | None:
    """The diagnosis for a failed docker command's output, or None. `probe(argv) -> output`
    runs a read-only command on the machine it failed on."""
    if _KEYCHAIN.search(output):
        return _keychain()
    if _NAME_TAKEN.search(output):
        return _name_taken(output, probe)
    return None
