"""Where a hosted server's Node and package are on THIS machine — read from the environment.

Each plane sets them (infra P2): the cloud image bakes the package and points at its `node`;
the desktop points at Electron's own binary (`VARIC_HOSTED_NODE_IS_ELECTRON=1`, which runs it
as Node with `ELECTRON_RUN_AS_NODE=1`) and at the package it downloaded on first add. Missing
is `HostedNotInstalled`, a sentence, never a crash: on the desktop it is the cue to download.
"""

import os
import shutil
from pathlib import Path

from .base import HostedNotInstalled

NODE_ENV = 'VARIC_HOSTED_NODE'
ELECTRON_ENV = 'VARIC_HOSTED_NODE_IS_ELECTRON'
NO_NODE = 'there is no Node here to run {name} with'
#: Node's own options, on both planes, before the script: trust the OS store's certificates
#: (macOS keychain, Windows store, the image's CA bundle) as well as Node's bundled ones, so a
#: private or corporate CA works. Node 22.15+ and Electron 45 (Node 24); Node 20 refuses it.
NODE_OPTIONS = ('--use-system-ca',)
NOT_INSTALLED = '{name} is not installed here yet'


def dir_env(hosted) -> str:
    return f'VARIC_HOSTED_{hosted.id.upper()}_DIR'


def node(hosted, environ=os.environ) -> tuple[str, dict]:
    """`(command, env)`: the Node binary, and what its child needs to run as plain Node. Its
    argv starts with `NODE_OPTIONS`, then the script."""
    # A path, or a bare name looked up on PATH: the cloud image sets `node`, the desktop
    # Electron's own absolute path.
    raw = (environ.get(NODE_ENV) or '').strip()
    command = shutil.which(raw, path=environ.get('PATH')) if raw else None
    if not command:
        raise HostedNotInstalled(NO_NODE.format(name=hosted.name))
    electron = (environ.get(ELECTRON_ENV) or '').strip() == '1'
    return command, ({'ELECTRON_RUN_AS_NODE': '1'} if electron else {})


def package_dir(hosted, environ=os.environ) -> Path:
    """The directory whose `node_modules/<package>/<entry>` exists."""
    raw = (environ.get(dir_env(hosted)) or '').strip()
    root = Path(raw) if raw else None
    if root is None or not (root / 'node_modules' / hosted.package / hosted.entry).is_file():
        raise HostedNotInstalled(NOT_INSTALLED.format(name=hosted.name))
    return root


def entry(hosted, root) -> str:
    return str(root / 'node_modules' / hosted.package / hosted.entry)


#: Varic's own MongoDB probe ships IN this package, so it travels wherever the backend code
#: does — the cloud image and the desktop bundle — and the pinned server package stays exactly
#: what npm published. Run with NODE_PATH at that package's `node_modules`.
PROBE = Path(__file__).resolve().parent / 'probe.mjs'
