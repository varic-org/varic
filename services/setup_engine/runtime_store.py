"""The runtime store on disk: layout, completion markers, locks and the size cap (plan §1.11).

    <root>/<slug>/mise/installs/<tool>/<ver>/      what mise installed (slug: the image, or `native`)
    <root>/<slug>/rustup/toolchains/<ver>-<triple>/
    <root>/<slug>/.varic-ok/<tool>@<ver>.json      the marker: written LAST, after a smoke run
    <root>/.locks/<slug>/<tool>@<ver>.lock         EX while filling, SH while a run uses it
    <root>/.build/<id>/                            one fill's HOME, TMPDIR and mise cache

An entry without a marker does not exist: nothing reads it, and the next fill or GC wipes it.
Markers sit beside the installs, not inside them, so evicting one is "drop the marker, then the
folders" and a half-evicted entry already reads as absent. Only Varic's own process writes here;
the cage gets `<root>/<slug>` read-only and the laptop's sandbox denies every write to `<root>`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time

try:
    import fcntl
except ImportError:  # Windows: the store has one writer per machine and is unproven there.
    fcntl = None

from setup_core.runtimes import RuntimeStop

NATIVE = 'native'
MARKERS = '.varic-ok'
LOCKS = '.locks'
BUILD = '.build'
NEUTRAL = '.neutral'
#: An install folder no marker names, or a fill's scratch, this old is a dead fill's leftover.
STALE_S = 3600
GB = 1024**3


def slug(image: str) -> str:
    """`node:22` -> `node_22`: compiled runtimes link the image's libc, so each image has its own."""
    return re.sub(r'[^a-z0-9]+', '_', (image or '').lower()).strip('_') or NATIVE


def du(path: str) -> int:
    total = 0
    for top, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(top, name)).st_size
            except OSError:
                continue
    return total


class Store:
    def __init__(self, root: str, slug_: str, max_gb: float = 20):
        self.root = root
        self.slug = slug_
        self.dir = os.path.join(root, slug_)
        self.max_bytes = int(max_gb * GB)
        for d in (self.dir, os.path.join(self.dir, MARKERS), os.path.join(root, LOCKS, slug_),
                  os.path.join(root, BUILD)):  # fmt: skip
            os.makedirs(d, exist_ok=True)
        neutral = os.path.join(root, NEUTRAL)
        if not os.path.isdir(neutral):
            os.makedirs(neutral)
            os.chmod(neutral, 0o555)

    @property
    def neutral(self) -> str:
        return os.path.join(self.root, NEUTRAL)

    # -- markers ---------------------------------------------------------------------------
    def _marker(self, tool: str, version: str, slug_: str = '') -> str:
        return os.path.join(self.root, slug_ or self.slug, MARKERS, f'{tool}@{version}.json')

    def read(self, tool: str, version: str) -> dict | None:
        try:
            with open(self._marker(tool, version), encoding='utf-8') as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return None
        paths = [os.path.join(self.dir, p) for p in data.get('paths') or ()]
        return data if paths and all(os.path.isdir(p) for p in paths) else None

    def mark(self, tool: str, version: str, data: dict) -> dict:
        data = {**data, 'tool': tool, 'version': version, 'last_used': time.time()}
        data.setdefault('filled_at', data['last_used'])
        path = self._marker(tool, version)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.tmp-')
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, sort_keys=True)
        os.replace(tmp, path)
        return data

    def touch(self, tool: str, version: str) -> None:
        data = self.read(tool, version)
        if data is not None:
            self.mark(tool, version, data)

    def wipe(self, rel_paths) -> None:
        for rel in rel_paths:
            shutil.rmtree(os.path.join(self.dir, rel), ignore_errors=True)

    # -- locks -----------------------------------------------------------------------------
    def lock(self, tool: str, version: str, *, exclusive: bool, block: bool = True, slug_=''):
        """An open fd holding the lock, or None when `block=False` and someone else has it."""
        path = os.path.join(self.root, LOCKS, slug_ or self.slug, f'{tool}@{version}.lock')
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        if fcntl is None:
            return fd
        flags = (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | (0 if block else fcntl.LOCK_NB)
        try:
            fcntl.flock(fd, flags)
        except BlockingIOError:
            os.close(fd)
            return None
        return fd

    @staticmethod
    def share(fd) -> None:
        """EX -> SH once the fill is done: the run keeps using what it just filled."""
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_SH)

    # -- scratch ---------------------------------------------------------------------------
    def build_dir(self) -> str:
        path = tempfile.mkdtemp(prefix='fill-', dir=os.path.join(self.root, BUILD))
        for d in ('home', 'tmp', 'cache', 'state', 'config', 'neutral'):
            os.makedirs(os.path.join(path, d))
        os.chmod(os.path.join(path, 'neutral'), 0o555)
        return path

    # -- the cap ---------------------------------------------------------------------------
    def entries(self) -> list:
        """(slug, marker dict) for every complete entry in every namespace."""
        out = []
        for name in sorted(os.listdir(self.root)):
            folder = os.path.join(self.root, name, MARKERS)
            if name.startswith('.') or not os.path.isdir(folder):
                continue
            for f in sorted(os.listdir(folder)):
                if not f.endswith('.json'):
                    continue
                try:
                    with open(os.path.join(folder, f), encoding='utf-8') as fh:
                        out.append((name, json.load(fh)))
                except (OSError, ValueError):
                    continue
        return out

    def used_bytes(self) -> int:
        return sum(int(d.get('size_bytes') or 0) for _, d in self.entries())

    def gc(self, estimate_mb: int = 0, *, now: float | None = None) -> None:
        """Make room for `estimate_mb`: dead fills first, then least-recently-used entries no
        run holds. RuntimeStop when everything left is in use, or the disk itself is short."""
        now = time.time() if now is None else now
        self._sweep(now)
        need = int(estimate_mb) * 1024 * 1024
        entries = sorted(self.entries(), key=lambda e: float(e[1].get('last_used') or 0))
        used = sum(int(d.get('size_bytes') or 0) for _, d in entries)
        for name, data in entries:
            if used + need <= self.max_bytes:
                break
            fd = self.lock(data['tool'], data['version'], exclusive=True, block=False, slug_=name)
            if fd is None:
                continue
            try:
                os.unlink(self._marker(data['tool'], data['version'], name))
                for rel in data.get('paths') or ():
                    shutil.rmtree(os.path.join(self.root, name, rel), ignore_errors=True)
                used -= int(data.get('size_bytes') or 0)
            finally:
                os.close(fd)
        if used + need > self.max_bytes:
            raise RuntimeStop(
                f'The runtime store is full ({used / GB:.1f} of {self.max_bytes / GB:.0f} GB, '
                'every runtime in it is in use by a setup running now). Wait for those to '
                'finish, or raise VARIC_RUNTIME_STORE_MAX_GB.'
            )
        free = shutil.disk_usage(self.root).free
        if need and free < need * 3:
            raise RuntimeStop(
                f'This machine has {free / GB:.1f} GB free, and installing this runtime needs '
                f'about {need * 3 / GB:.1f} GB while it unpacks. Free some disk, then set up again.'
            )

    def _sweep(self, now: float) -> None:
        build = os.path.join(self.root, BUILD)
        for name in os.listdir(build):
            path = os.path.join(build, name)
            if now - os.lstat(path).st_mtime > STALE_S:
                shutil.rmtree(path, ignore_errors=True)
        for name in os.listdir(self.root):
            if name.startswith('.'):
                continue
            named = set()
            folder = os.path.join(self.root, name)
            for slug_, data in self.entries():
                if slug_ == name:
                    named.update(os.path.normpath(p) for p in data.get('paths') or ())
            for parent in ('mise/installs/*', 'rustup/toolchains'):
                for path in _children(folder, parent):
                    rel = os.path.relpath(path, folder)
                    if os.path.islink(path):
                        if not os.path.exists(path):
                            os.unlink(path)
                        continue
                    if rel not in named and now - os.lstat(path).st_mtime > STALE_S:
                        shutil.rmtree(path, ignore_errors=True)


def wipe(store_dir: str, tool: str, version: str) -> None:
    """A failed fill leaves nothing in the store: not the half-built version, not the aliases
    mise linked to it (`3.1` -> `3.1.4`), not its `.mise.backend.toml` once no version is left,
    and not the shims of its binaries."""
    mise = os.path.join(store_dir, 'mise')
    base = os.path.join(mise, 'installs')
    for d in os.listdir(base) if os.path.isdir(base) else ():
        folder = os.path.join(base, d)
        if not (d == tool or d.endswith(f'-{tool}')) or not os.path.isdir(folder):
            continue
        path = os.path.join(folder, version)
        bins = os.path.join(path, 'bin')
        names = set(os.listdir(bins)) if os.path.isdir(bins) else set()
        if os.path.lexists(path):
            shutil.rmtree(path, ignore_errors=True)
        for name in os.listdir(folder):
            link = os.path.join(folder, name)
            if os.path.islink(link) and not os.path.exists(link):
                os.remove(link)
        left = [n for n in os.listdir(folder) if os.path.isdir(os.path.join(folder, n))]
        if left:
            continue
        shutil.rmtree(folder, ignore_errors=True)
        for name in names | {tool}:
            shim = os.path.join(mise, 'shims', name)
            if os.path.lexists(shim):
                os.remove(shim)


def _children(folder: str, pattern: str) -> list:
    """`mise/installs/*` -> every <tool>/<ver> under installs; `rustup/toolchains` -> each one."""
    base, star = (pattern[:-2], True) if pattern.endswith('/*') else (pattern, False)
    top = os.path.join(folder, base)
    if not os.path.isdir(top):
        return []
    level = [os.path.join(top, n) for n in sorted(os.listdir(top))]
    if not star:
        return level
    return [os.path.join(d, n) for d in level if os.path.isdir(d) and not os.path.islink(d)
            for n in sorted(os.listdir(d))]  # fmt: skip
