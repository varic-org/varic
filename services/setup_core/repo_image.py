"""The image a repository declares for its own code, and the build that makes it.

A project whose compose file builds its code from a Dockerfile, or that has a Dockerfile at its
root, already says what its code runs on: the system packages, the runtime and the folder its
settings name (`/app`). Setting it up on a generic image instead meets the difference on every
line that assumed the image -- the paths, the libraries, the versions. So on a box Varic can
build that image and run setup inside it (`setup_engine.image_turn`); a repository with no
Docker files never gets here and loses nothing.

Read from the files only: the compose service that runs this repository's code
(`compose_app.detect`), else the root `Dockerfile`. A Dockerfile in a subfolder is never
guessed at. Stdlib leaf.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field

from setup_core import compose_app

#: Every image Varic builds carries these, so it can find and remove its own and nothing else.
LABEL = 'varic.repo-image'
PROJECT_LABEL = 'varic.project'
_PLATFORM = re.compile(r'^\s*FROM\s+--platform=(\S+)', re.I | re.M)
_ARCH = {'amd64': 'amd64', 'x86_64': 'amd64', 'arm64': 'arm64', 'aarch64': 'arm64'}


@dataclass
class Source:
    """What is built and where its code goes. Paths are relative to the repository root."""

    kind: str  # 'compose' | 'dockerfile'
    file: str  # what declared it: the compose file, or `Dockerfile`
    context: str
    dockerfile: str
    target: str = ''  # the stage; '' is the last one
    args: dict = field(default_factory=dict)  # literal build args only
    mount: str = ''  # where the compose file puts the code; '' is the image's WORKDIR
    volumes: list = field(default_factory=list)  # the compose file's anonymous volumes
    service: str = ''


def _inside(root: str, rel: str, *, file: bool = True) -> bool:
    """`rel` really is in the repository: not absolute, and no symlink out of it. A host file
    built as a Dockerfile would put its own lines in the build's error, in the thread."""
    if os.path.isabs(rel):
        return False
    top = os.path.realpath(root)
    real = os.path.realpath(os.path.join(top, rel))
    if real != top and not real.startswith(top + os.sep):
        return False
    return os.path.isfile(real) if file else os.path.isdir(real)


def _literal(args: dict) -> dict:
    """Only what needs no environment: `${TOKEN}` and a bare name are the person's to give."""
    return {k: v for k, v in args.items() if v and '$' not in v}


def find(root: str) -> Source | None:
    for app in compose_app.detect(root):
        if app.folder != '.' or not compose_app.mountable([app]):
            continue
        dockerfile = os.path.normpath(os.path.join(app.folder, app.dockerfile or 'Dockerfile'))
        if _inside(root, dockerfile) and _inside(root, app.folder, file=False):
            return Source('compose', app.file, '.', dockerfile, app.stage, _literal(app.args),
                          os.path.normpath(app.target), list(app.volumes), app.service)  # fmt: skip
    if _inside(root, 'Dockerfile'):
        return Source('dockerfile', 'Dockerfile', '.', 'Dockerfile')
    return None


def tag(pid, src: Source, root: str) -> str:
    """`varic-repo/p<pid>:<12 hex>`, from what decides the image: the Dockerfile's path and
    bytes, the stage and the args. The builder's own layer cache decides what is stale."""
    h = hashlib.sha256(f'{src.dockerfile}\0{src.target}\0'.encode())
    with open(os.path.join(root, src.dockerfile), 'rb') as fh:
        h.update(fh.read())
    for k in sorted(src.args):
        h.update(f'\0{k}={src.args[k]}'.encode())
    return f'varic-repo/p{pid}:{h.hexdigest()[:12]}'


def build_argv(bin_: str, src: Source, tag_: str, *, proxy: str = '', network: str = '') -> list:
    """Run from the repository root. `network`: the walled network a podman build goes
    through; `proxy`: the deployment's egress proxy, as the build args every tool reads."""
    pid = tag_.split(':')[0].rsplit('/p', 1)[-1]
    argv = [bin_, 'build', '--tag', tag_, '--label', f'{LABEL}=1',
            '--label', f'{PROJECT_LABEL}={pid}', '--file', src.dockerfile]  # fmt: skip
    if src.target:
        argv += ['--target', src.target]
    for k, v in sorted(_literal(src.args).items()):
        argv += ['--build-arg', f'{k}={v}']
    if proxy:
        argv += ['--build-arg', f'HTTP_PROXY={proxy}', '--build-arg', f'HTTPS_PROXY={proxy}']
    if network:
        argv += ['--network', network]
    return [*argv, src.context]


def foreign_arch(root: str, src: Source, arch: str) -> str:
    """Why this box cannot build it (a stage pinned to another CPU), or ''. No emulation."""
    with open(os.path.join(root, src.dockerfile), encoding='utf-8', errors='replace') as fh:
        text = fh.read()
    for plat in _PLATFORM.findall(text):
        want = _ARCH.get(plat.rsplit('/', 1)[-1].lower()) if '$' not in plat else None
        if want and arch and want != arch:
            return (
                f'`{src.dockerfile}` builds for {plat} and this machine is {arch}, so Varic '
                "set up without the repository's own image."
            )
    return ''


def question(src: Source) -> str:
    """The card: what would be built, that it runs here, and that it is asked once."""
    stage = f', stage `{src.target}`' if src.target else ''
    via = f' (as `{src.file}` service `{src.service}` does)' if src.service else ''
    return (
        f"Set up inside this repository's own image? Varic would build `{src.dockerfile}`"
        f'{stage}{via} and run setup in it. Building runs the steps in that Dockerfile on '
        'this machine. Asked once for this project; no keeps the usual setup.'
    )
