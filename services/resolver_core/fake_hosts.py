"""In-memory seam implementations for the DETERMINISTIC test tier.

READ THIS BEFORE QUOTING ANY TEST THAT USES THEM. `ScriptedModel` is not a model. Every
suite built on it proves PLUMBING — that a tool call reaches the repo, that a band is
computed from the signals it was given, that a verdict is written. It cannot tell you
whether the resolver finds the right code, because the component whose behaviour is in
question has been replaced by a list of canned replies. That is `BUILDING_SMART_FEATURES`
R1, and the 39/39-that-meant-nothing is why this warning is in the source and not in a
review comment.

The tier that IS evidence is `test_real_model.py`.
"""

import re

from .seams import GrepHit, ModelReply, Shot, ToolCall


class FakeRepo:
    """`RepoTools` over a {path: text} dict. Same ordering guarantees as `repo_fs`."""

    def __init__(self, files: dict):
        self.files = dict(files)
        self.calls: list = []

    def grep(self, pattern: str, *, glob: str | None = None, limit: int = 60) -> list:
        self.calls.append(('grep', pattern, glob))
        needle = re.compile(pattern)
        selector = re.compile(glob) if glob else None
        hits = []
        for path in sorted(self.files):
            if selector and not selector.search(path):
                continue
            for number, line in enumerate(self.files[path].splitlines(), 1):
                if needle.search(line):
                    hits.append(GrepHit(path, number, line.strip()))
                    if len(hits) >= limit:
                        return hits
        return hits

    def read_file(self, path: str, *, start: int = 1, end: int | None = None) -> str:
        self.calls.append(('read_file', path, start))
        if path not in self.files:
            raise FileNotFoundError(path)
        lines = self.files[path].splitlines()
        stop = len(lines) if end is None else min(end, len(lines))
        return '\n'.join(f'{n}\t{lines[n - 1]}' for n in range(max(1, start), stop + 1))

    def list_dir(self, path: str = '') -> list:
        self.calls.append(('list_dir', path, None))
        prefix = (path.rstrip('/') + '/') if path else ''
        names = set()
        for candidate in self.files:
            if not candidate.startswith(prefix):
                continue
            rest = candidate[len(prefix) :]
            names.add(rest.split('/')[0] + ('/' if '/' in rest else ''))
        if not names:
            raise FileNotFoundError(path)
        return sorted(names)

    def exists(self, path: str) -> bool:
        return path in self.files or any(f.startswith(path.rstrip('/') + '/') for f in self.files)


class ScriptedModel:
    """A canned reply per turn. NOT A MODEL — see the module docstring."""

    def __init__(self, script):
        self.script = list(script)
        self.turns = 0
        self.systems: list = []
        self.transcripts: list = []

    def run_turn(self, *, system, transcript, tools) -> ModelReply:
        self.systems.append(system)
        self.transcripts.append(list(transcript))
        if self.turns >= len(self.script):
            self.turns += 1
            return ModelReply(text='(the script ran out)')
        step = self.script[self.turns]
        self.turns += 1
        if isinstance(step, str):
            return ModelReply(text=step)
        name, args = step
        return ModelReply(text='', calls=(ToolCall(name=name, args=args),))


class ListSink:
    def __init__(self):
        self.verdicts: list = []

    def record(self, verdict) -> None:
        self.verdicts.append(verdict)


class DictShots:
    """`ShotStore` over a {asset_id: bytes} dict. Unknown ids answer None, as a real store
    does for a crop whose upload has not landed — the case the whole seam exists for."""

    def __init__(self, images: dict, media_type: str = 'image/webp'):
        self.images = dict(images)
        self.media_type = media_type
        self.asked: list = []

    def fetch(self, asset_id: str):
        self.asked.append(asset_id)
        data = self.images.get(asset_id)
        if data is None:
            return None
        return Shot(asset_id=asset_id, media_type=self.media_type, data=data)


class BrokenShots:
    """A store that raises. A picture is never worth failing a mark over, and the only way
    to prove that is to have one blow up mid-loop."""

    def fetch(self, asset_id: str):
        raise RuntimeError('the asset volume is not mounted')
