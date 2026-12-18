"""The web frontends a repository declares, found by Varic, not by the agent (R866).

A setup that brought up the backend and left the frontend dark was called working: the agent
chose what to start, and its end check proved only the part it started. A frontend is found
here from the files -- a package.json whose dev script runs a web framework's dev server --
and a run is verified only when Varic's end check loaded each one's page. Libraries, Storybook
and build-only packages declare no such script, so they are never asked for.
"""

from __future__ import annotations

import json
import os
import re

#: A dev server, by the framework's own command. `vite build` is a build, not a server.
_SERVER = re.compile(
    r'\b(next dev|vite(?!\s+(?:build|preview))(?:\s|$)|nuxi? dev|astro dev|remix(?:-serve| vite:dev| dev)'
    r'|react-scripts start|ng serve|svelte-kit dev)'
)
#: The port each framework serves on when the script names none.
_DEFAULT_PORT = {
    'next': 3000,
    'vite': 5173,
    'nuxt': 3000,
    'nuxi': 3000,
    'astro': 4321,
    'remix': 3000,
    'react-scripts': 3000,
    'ng': 4200,
    'svelte-kit': 5173,
}
_PORT = re.compile(r'(?:\s-p|--port)[ =]?(\d{2,5})\b|\bPORT=(\d{2,5})\b')
_SKIP = {
    'node_modules',
    '.git',
    'docs',
    'doc',
    'examples',
    'example',
    'e2e',
    'test',
    'tests',
    'storybook',
    '.storybook',
    'dist',
    'build',
    '.next',
}
_SCRIPTS = ('dev', 'start', 'serve')
_DEPTH = 3


def find(root: str) -> list[dict]:
    """`[{dir, script, command, port}]` for every package that runs a web dev server. `dir` is
    relative to `root` ('.' for the root itself)."""
    found = []
    for here, dirs, files in os.walk(root):
        rel = os.path.relpath(here, root)
        depth = 0 if rel == '.' else rel.count(os.sep) + 1
        dirs[:] = [d for d in dirs if d not in _SKIP and depth < _DEPTH]
        if 'package.json' not in files:
            continue
        try:
            with open(os.path.join(here, 'package.json'), encoding='utf-8') as fh:
                scripts = (json.load(fh) or {}).get('scripts') or {}
        except (OSError, ValueError, AttributeError):
            continue
        for name in _SCRIPTS:
            command = scripts.get(name) if isinstance(scripts, dict) else None
            server = _SERVER.search(command) if isinstance(command, str) else None
            if server:
                found.append(
                    {
                        'dir': rel,
                        'script': name,
                        'command': command,
                        'port': _port(command, server.group(1)),
                    }
                )
                break
    return found


def root_of(shell) -> str:
    """The host folder of the project's own files ('' for a shell that has none)."""
    return getattr(getattr(shell, '_originals', None), 'root', '') or ''


def _port(command: str, server: str) -> int:
    m = _PORT.search(command)
    if m:
        return int(m.group(1) or m.group(2))
    return _DEFAULT_PORT.get(server.split()[0].split('-serve')[0], 3000)


def _where(fe: dict) -> str:
    folder = 'the project folder' if fe['dir'] == '.' else f'`{fe["dir"]}`'
    return f'`npm run {fe["script"]}` in {folder} (port {fe["port"]})'


def facts(root: str) -> str:
    """What the first prompt is told: each frontend, and that the end check must load it."""
    found = find(root) if root else []
    if not found:
        return ''
    lines = '\n'.join(f'- {_where(fe)}' for fe in found)
    return (
        '\n\nVaric found the web frontends people use in this project. Start each one as a background '
        'service and put its page in your end check -- a run that leaves one dark is not '
        f'working:\n{lines}'
    )


def _ports(end_check) -> set:
    text = json.dumps(end_check or [])
    return {
        int(p) for p in re.findall(r'(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]):(\d{2,5})', text)
    }


def unchecked(root: str, end_check) -> list[str]:
    """A problem per frontend the end check never loaded (none when it loaded them all)."""
    checked = _ports(end_check)
    return [
        f"the web frontend {_where(fe)} was not started, or Varic's end check never loaded "
        'it. Start it as a background service and add its page to the end check.'
        for fe in (find(root) if root else [])
        if fe['port'] not in checked
    ]
