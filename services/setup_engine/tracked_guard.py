"""Setup never changes the project's code: tracked files a command changed, noticed and put back.

`write_file` already refuses a tracked file, but a command reaches them too -- found live, an
unlocked `npm install` and then `npm install @clerk/nextjs@latest` rewrote package.json, and the
run blamed the project's source for the incompatibility it had just made.

Answered on the HOST, identically on both planes, and safely against a container: git runs
once, at construction, before any command has; after that a command's changes are found by
stat, confirmed against the committed blob read through the gitdir resolved then (never
through the workspace's `.git`, which a container can replace), and written back with no
symlink followed anywhere on the path (`open_within`).
"""

from __future__ import annotations

import os
import stat
import subprocess
import time

# How long the snapshot waits out a file written just before it. Linux stamps mtime from a
# COARSE clock (one kernel tick: 4 ms at HZ=250, 10 ms at HZ=100), so a same-size rewrite
# inside the tick the snapshot saw leaves (size, mtime, mode) identical and `changed()` never
# looks — git's "racy clean" problem. Found on an arm64 CI box (kernel 5.15, HZ=250): `cp` of
# a same-size file over package.json went unnoticed 2 runs in 6. Two ticks at HZ=100.
COARSE_TICK_NS = 20_000_000


def open_within(root: str, rel: str, mode: int = os.O_WRONLY | os.O_CREAT | os.O_TRUNC) -> int:
    """Open `root/rel`, refusing a symlink at ANY component.

    `realpath` then `open` is a race: between the check and the open the container can swap
    a directory on the rw mount for a symlink, and the host follows it. Walking from the
    root with `dir_fd` and `O_NOFOLLOW` on every step means a symlink anywhere in the path
    is an error rather than a redirect. Missing directories are created on the way.
    """
    parts = [p for p in rel.split('/') if p and p != '.']
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        for part in parts[:-1]:
            try:
                nxt = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                os.mkdir(part, dir_fd=fd)
                nxt = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = nxt
        return os.open(parts[-1], mode | os.O_NOFOLLOW, 0o666, dir_fd=fd)
    finally:
        os.close(fd)


def _git(cwd: str, *args: str) -> bytes | None:
    try:
        done = subprocess.run(
            ['git', '-c', 'core.fsmonitor=false', *args], cwd=cwd, capture_output=True, timeout=60
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def _stamp(root: str, rel: str):
    try:
        st = os.lstat(os.path.join(root, rel))
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns, st.st_mode) if stat.S_ISREG(st.st_mode) else 'other'


def _wait_out_tick(newest_ns: int) -> None:
    """Sleep past the tick of the freshest recorded mtime, so any later write stamps later and
    an equal stamp really means unchanged. A no-op unless a file is that fresh; capped, so a
    future mtime cannot stall."""
    wait = newest_ns + COARSE_TICK_NS - time.time_ns()
    if wait > 0:
        time.sleep(min(wait, COARSE_TICK_NS) / 1e9)


class TrackedGuard:
    """The tracked regular files under `root`, as they were before any command ran."""

    def __init__(self, root: str):
        self.root = os.path.realpath(root) if root else ''
        where = (
            _git(self.root, 'rev-parse', '--absolute-git-dir', '--show-prefix') if root else None
        )
        listed = _git(self.root, 'ls-files', '-z') if where else None
        self._gitdir, _, self._prefix = (where or b'').decode().partition('\n')
        self._prefix = self._prefix.strip()
        names = (p.decode('utf-8', 'surrogateescape') for p in (listed or b'').split(b'\0') if p)
        self._snap = {}
        for rel in names:
            stamp = _stamp(self.root, rel)
            if isinstance(stamp, tuple):
                self._snap[rel] = stamp
        _wait_out_tick(max((s[1] for s in self._snap.values()), default=0))

    def _blob(self, rel: str) -> bytes | None:
        return _git(
            self._gitdir,
            f'--git-dir={self._gitdir}',
            'cat-file',
            'blob',
            f'HEAD:{self._prefix}{rel}',
        )

    def _content(self, rel: str) -> bytes | None:
        try:
            fd = open_within(self.root, rel, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            return None
        with os.fdopen(fd, 'rb') as fh:
            return fh.read() if stat.S_ISREG(os.fstat(fh.fileno()).st_mode) else None

    def changed(self) -> list:
        """Tracked files whose content is no longer what was committed. A touch is not a change."""
        out = []
        for rel, was in self._snap.items():
            now = _stamp(self.root, rel)
            if now == was:
                continue
            if isinstance(now, tuple) and self._content(rel) == self._blob(rel):
                self._snap[rel] = now
                _wait_out_tick(now[1])
                continue
            out.append(rel)
        return sorted(out)

    def restore(self, files) -> list:
        """Put each file back as committed. Returns the ones that could not be."""
        failed = []
        for rel in files:
            blob = self._blob(rel)
            try:
                if blob is None:
                    raise OSError('not in HEAD')
                fd = open_within(self.root, rel)
                with os.fdopen(fd, 'wb') as fh:
                    fh.write(blob)
            except OSError:
                failed.append(rel)
                continue
            self._snap[rel] = _stamp(self.root, rel)
        _wait_out_tick(max((s[1] for s in self._snap.values() if isinstance(s, tuple)), default=0))
        return failed

    def keep(self, files) -> None:
        """The person allowed the command that changed these: no longer watched."""
        for rel in files:
            self._snap.pop(rel, None)

    def pristine(self, rel: str) -> bool:
        """A tracked file that still reads exactly as committed. Content, never a timestamp."""
        return rel in self._snap and self._content(rel) == self._blob(rel)


#: Folders a package manager fills. Never walked: what is in them was installed, not written.
INSTALLED = frozenset(
    {'.venv', 'venv', 'node_modules', 'vendor', 'site-packages', '.tox', '__pypackages__'}
)
#: How many files the snapshot holds. Past it a file is not known, so it reads as setup's.
MAX_ORIGINALS = 50_000


def _identity(path: str):
    """What cannot stay the same when a file is written, replaced, renamed over or copied
    into place. `ctime` is the kernel's: no `touch -t`, `cp -p` or `utime` sets it."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    return (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


class Originals:
    """The files the project folder held before any command ran: which code is the PROJECT's.

    Whose a file is cannot rest on its modification time -- `touch -t`, `cp -p` and `mv` all
    hand a new file an old one. So every file is recorded up front by inode, size and both
    kernel timestamps; a file is the project's own when it is still that same file, or when the
    repository tracks it and it still reads as committed (`chmod +x gradlew` changes nothing
    that matters). Anything else in the folder arrived during this setup.
    """

    def __init__(self, root: str, guard: TrackedGuard):
        self.root = os.path.realpath(root) if root else ''
        self._guard = guard
        self._was: dict = {}
        for folder, dirs, files in os.walk(self.root) if self.root else ():
            dirs[:] = [d for d in dirs if d != '.git' and d not in INSTALLED]
            for name in files:
                path = os.path.join(folder, name)
                was = _identity(path)
                if was is not None:
                    self._was[path] = was
            if len(self._was) >= MAX_ORIGINALS:
                break
        _wait_out_tick(max((w[3] for w in self._was.values()), default=0))

    def has(self, full: str) -> bool:
        """`full` (resolved) is a file the project had before setup, unchanged since."""
        if not self.root:
            return False
        was = self._was.get(full)
        if was is not None and was == _identity(full):
            return True
        return self._guard.pristine(os.path.relpath(full, self.root))
