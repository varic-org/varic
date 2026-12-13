"""Setup inside the repository's own image, as a conversation opens it on a box.

Kept out of `conversation.py` (the 500-line wall). `open_` runs after the deploy evidence and
before the runtime pre-step, so the store and the cage both start from the choice:

1. Only on a box (`machine` is a cage factory) that hands an `ImageCtx`, and only for a
   repository that declares an image (`setup_core.repo_image.find`). Anything else returns
   None and the run is exactly what it was.
2. Asked once per project (`repo-image:<pid>` permission card, which Auto never answers --
   `ask_keys`). The answer is kept by the server; unanswered by `idle_s`, nothing is kept.
3. Built (`image_build.build`), looked inside (`probe`), the project's older images pruned.

Every way it does not happen is one sentence in the thread and the usual setup after it.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

from setup_core import ask_keys, compose_app, dbdetect, flag, repo_image, runtimes
from setup_engine import cage_net, image_build
from setup_engine.runtime_install import SMOKE

WHERE = "this repository's own image"
_NONE = "so Varic set up without the repository's own image"


@dataclass(frozen=True)
class ImageCtx:
    """What the box knows: the project, its engine, the kept answer ('yes'/'no'/''), and the
    cage's `--user` there ('' under rootless podman)."""

    pid: object
    runtime: object
    allowed: str = ''
    user: str = ''


@dataclass(frozen=True)
class Chosen:
    image: str
    root: str
    volumes: tuple
    user: str
    provided: frozenset = field(default_factory=frozenset)
    glibc: bool = False
    store: str = ''
    file: str = ''

    def cage(self) -> dict:
        return {'root': self.root, 'volumes': self.volumes, 'where': WHERE}


def _say(conv, text: str) -> None:
    conv._emit({'event': 'said', 'text': text})


def open_(conv) -> Chosen | None:
    ctx = getattr(conv, 'image_ctx', None)
    if ctx is None or not callable(conv._machine_spec):
        return None
    root = conv._ws.path
    src = repo_image.find(root)
    if src is None:
        return None
    why = _before(conv, ctx, src, root)
    if why:
        _say(conv, why)
        return None
    tag = repo_image.tag(ctx.pid, src, root)
    network = cage_net.network(ctx.runtime)
    why = image_build.build(ctx.runtime.bin, root, src, tag, proxy=flag.proxy(), network=network,
                            emit=_step(conv), cancel=conv.cancel)  # fmt: skip
    if why:
        _say(conv, why)
        return None
    user = ctx.user or '0:0'
    langs = [(n.lang, *SMOKE[n.lang]) for n in runtimes.detect(root) if n.lang in SMOKE]
    got = image_build.probe(ctx.runtime.bin, tag, mount=src.mount, langs=langs, user=user,
                            workspace=root)  # fmt: skip
    why = got if isinstance(got, str) else _musl(langs, got) or _db(conv, root, got)
    if why:
        _say(conv, why)
        return None
    image_build.prune(ctx.runtime.bin, ctx.pid, tag)
    vols = [f'{got.root}/{d}' for d in got.deps if not os.path.lexists(os.path.join(root, d))]
    vols += [v for v in src.volumes if not compose_app.reserved(v)]
    stage = f', stage `{src.target}`' if src.target else ''
    _say(conv, f'Setting up inside {WHERE} (`{src.dockerfile}`{stage}), with the project at '
               f'`{got.root}`.')  # fmt: skip
    return Chosen(tag, got.root, tuple(dict.fromkeys(vols)), user, frozenset(got.provided),
                  got.glibc, f'varic-repo-p{ctx.pid}-glibc{got.libc}', src.dockerfile)  # fmt: skip


def _before(conv, ctx, src, root) -> str:
    """Why not, said before anything is asked or built; '' to go on."""
    if ctx.allowed == 'no':
        return (
            f'You chose the usual setup over {WHERE} for this project, so Varic set up without it.'
        )
    here = getattr(conv, 'here', None) or {}
    foreign = repo_image.foreign_arch(root, src, here.get('arch', ''))
    if foreign:
        return foreign
    if cage_net.network(ctx.runtime) and ctx.runtime.name != 'podman':
        return f"This box walls setup's network and docker cannot build through that wall, {_NONE}."
    if ctx.allowed == 'yes':
        return ''
    said = _ask(conv, ctx, src)
    if said is None:
        if conv.cancel.is_set():
            return 'Stopped.'
        return f'Nobody answered whether to use {WHERE}, so Varic set up without it. It asks again next time.'
    if said == 'no':
        return f'Setting up without {WHERE}, as you said. You will not be asked again for this project.'
    if said != 'yes':
        return (
            f'That was not a yes or a no, so Varic set up without {WHERE}. It asks again next time.'
        )
    return ''


def _ask(conv, ctx, src):
    """'yes' / 'no' / '' (neither), or None when nobody answered by `idle_s` or Stop was
    pressed (the card is then closed)."""
    stage = f' --target {src.target}' if src.target else ''
    cmd = f'{ctx.runtime.name} build -f {src.dockerfile}{stage} {src.context}'
    end = time.monotonic() + conv.idle_s
    while not conv.cancel.is_set():
        got = conv.inbox.ask(
            repo_image.question(src), options=('yes', 'no'), recommended='yes',
            kind='permission', name=cmd, key=f'{ask_keys.REPO_IMAGE}{ctx.pid}', origin=ask_keys.VARIC,
            why='builds the image the repository declares',
        )  # fmt: skip
        if got is not None:
            return ask_keys.choice(got)
        if time.monotonic() >= end:
            break
    conv.inbox.withdraw('nobody answered')
    return None


def _musl(langs, got) -> str:
    """A musl image (Alpine) missing a runtime the project declares: Varic's builds need glibc,
    so it could only end in a `blocked_by` -- never, for a Varic limit. The usual setup instead."""
    missing = [runtimes.LABELS[lang] for lang, *_ in langs if lang not in got.provided]
    if got.glibc or not missing:
        return ''
    return (
        f'The image has no {", ".join(missing)}, which this project declares, and is not '
        f'glibc-based, so Varic cannot add it there, {_NONE}.'
    )


def _db(conv, root, got) -> str:
    """A database the project needs runs inside the image (`varic-service`): glibc and a way to
    download it, or not this image."""
    db = dbdetect.detect(root, getattr(conv, 'env', {}))
    if not db or not db.get('local') or db.get('engine') == 'sqlite' or (got.glibc and got.fetch):
        return ''
    lacks = 'glibc' if not got.glibc else 'curl, wget, node or python3 to download it with'
    return (
        f'This project needs a {db["engine"]} database, which Varic runs inside the image, and '
        f'the image has no {lacks}, {_NONE}.'
    )


def _step(conv):
    def emit(ev):
        # The build is what the run is doing before any shell opens (`live.snapshot`).
        if ev.get('event') in ('step_started', 'step_finished'):
            conv.installing = (ev.get('id') or '') if ev['event'] == 'step_started' else ''
            conv.installing_at = time.monotonic()
        conv._emit(ev)

    return emit


def facts(conv) -> str:
    """What the first prompt says about it, or '' on the usual image."""
    c = getattr(conv, 'chosen', None)
    if c is None:
        return ''
    deps = ', '.join(f'`{v}`' for v in c.volumes)
    kept = (
        f' The dependency folders it built ({deps}) are in place over the project.' if deps else ''
    )
    return (
        f'Commands run inside {WHERE}, built from `{c.file}`: the project is at `{c.root}`, where '
        f'its settings expect it, and the image carries what the project declares.{kept} Use '
        "the image's own tools first; do not reinstall what it already has."
    )
