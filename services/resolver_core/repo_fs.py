"""A stdlib `RepoTools` over a checkout on disk.

The library does not REQUIRE a filesystem — `seams.RepoTools` is the contract and a host
may back it with a git object store, a cage, or an API. This implementation exists because
the hosts will mostly have a worktree anyway (`services/runner` already makes them), and
because the real-model test tier needs a real repo to search.

Deliberate properties:
  - stable ordering (sorted paths, ascending lines) — an agent loop that sees a different
    grep order on every run is not reproducible even with a fixed model;
  - a hard sandbox on every path. The paths come from a MODEL, which makes this a real
    boundary, and real boundaries get validated;
  - byte caps everywhere. A minified bundle is one 4 MB line and will otherwise land whole
    in a prompt.
"""

import os
import re

EXCLUDE_DIRS = frozenset(
    {
        '.git',
        'node_modules',
        '__pycache__',
        'dist',
        'build',
        '.venv',
        'venv',
        '.next',
        'coverage',
        '.mypy_cache',
        '.pytest_cache',
        'graphify-out',
    }
)
MAX_FILE_BYTES = 512 * 1024
MAX_LINE_CHARS = 400
MAX_READ_LINES = 400


class LocalRepoTools:
    """`RepoTools` over `root`. Read-only by construction: it has no write verb."""

    def __init__(self, root: str, *, exclude_dirs=EXCLUDE_DIRS):
        self.root = os.path.realpath(root)
        self._exclude = frozenset(exclude_dirs)
        self._files: list | None = None
        self._skipped: list | None = None

    # -- paths -------------------------------------------------------------
    def _abs(self, path: str) -> str:
        candidate = os.path.realpath(os.path.join(self.root, (path or '').lstrip('/')))
        if candidate != self.root and not candidate.startswith(self.root + os.sep):
            raise ValueError(f'path escapes the checkout: {path!r}')
        return candidate

    def files(self) -> list:
        if self._files is None:
            found = []
            for dirpath, dirnames, filenames in os.walk(self.root):
                dirnames[:] = sorted(d for d in dirnames if d not in self._exclude)
                rel_dir = os.path.relpath(dirpath, self.root)
                prefix = '' if rel_dir == '.' else rel_dir.replace(os.sep, '/') + '/'
                for name in sorted(filenames):
                    found.append(prefix + name)
            self._files = sorted(found)
        return self._files

    # -- seams.RepoTools ---------------------------------------------------
    def grep(self, pattern: str, *, glob: str | None = None, limit: int = 60) -> list:
        from .seams import GrepHit

        try:
            needle = re.compile(pattern)
        except re.error as exc:
            raise ValueError(f'bad regex {pattern!r}: {exc}') from exc
        selector = re.compile(glob) if glob else None
        hits = []
        for rel in self.files():
            if selector and not selector.search(rel):
                continue
            try:
                absolute = self._abs(rel)
            except ValueError:
                continue  # a symlink pointing out of the checkout is not repo content
            for number, line in self._lines(absolute):
                if needle.search(line):
                    hits.append(GrepHit(rel, number, line.strip()[:MAX_LINE_CHARS]))
                    if len(hits) >= limit:
                        return hits
        return hits

    def read_file(self, path: str, *, start: int = 1, end: int | None = None) -> str:
        absolute = self._abs(path)
        if not os.path.isfile(absolute):
            raise FileNotFoundError(path)
        problem = self._unreadable(absolute)
        if problem:
            # NOT '': an empty string renders as "(empty range)" and tells the agent the file
            # has no content, when the truth is that we could not fetch it. The two lead to
            # opposite next moves, and a bundle or a generated file is exactly where a mark's
            # code often lives.
            return f'(unreadable: {problem})'
        start = max(1, int(start or 1))
        stop = (
            start + MAX_READ_LINES - 1 if end is None else min(int(end), start + MAX_READ_LINES - 1)
        )
        out = []
        for number, line in self._lines(absolute):
            if number < start:
                continue
            if number > stop:
                break
            out.append(f'{number}\t{line.rstrip()[:MAX_LINE_CHARS]}')
        return '\n'.join(out)

    def list_dir(self, path: str = '') -> list:
        absolute = self._abs(path)
        if not os.path.isdir(absolute):
            raise FileNotFoundError(path)
        out = []
        for name in sorted(os.listdir(absolute)):
            if name in self._exclude:
                continue
            out.append(name + '/' if os.path.isdir(os.path.join(absolute, name)) else name)
        return out

    def exists(self, path: str) -> bool:
        try:
            return os.path.exists(self._abs(path))
        except ValueError:
            return False

    # -- what this view CANNOT see -----------------------------------------
    def unreadable_files(self, *, glob: str | None = None) -> list:
        """Repo paths matching `glob` whose contents `grep` could not see, in `files()` order.

        Out of band, and deliberately not a synthetic `GrepHit`: everything that measures a
        grep result measures `len()`, so a notice mixed into the hits would be counted as a
        hit — which is the exact miscount this exists to let a caller avoid."""
        if self._skipped is None:
            skipped = []
            for rel in self.files():
                try:
                    absolute = self._abs(rel)
                except ValueError:
                    continue  # a symlink out of the checkout is not repo content, not a gap
                if self._unreadable(absolute):
                    skipped.append(rel)
            self._skipped = skipped
        selector = re.compile(glob) if glob else None
        return [rel for rel in self._skipped if not selector or selector.search(rel)]

    # -- internals ---------------------------------------------------------
    def _lines(self, absolute: str):
        """Takes an ALREADY-VALIDATED absolute path, never a caller's path string.

        It used to re-derive one with a bare `os.path.join(self.root, rel)`, which POSIX
        resolves to the caller's string outright when that string is absolute — so a model
        asking for `/etc/passwd` was sandbox-checked against `<root>/etc/passwd` and then
        read from the host. One derivation (`_abs`), used by everyone, is the fix."""
        if self._unreadable(absolute):
            return
        try:
            with open(absolute, encoding='utf-8', errors='ignore') as handle:
                yield from enumerate(handle, 1)
        except (OSError, ValueError):
            return

    def _unreadable(self, absolute: str) -> str:
        """Why `_lines` will yield nothing for this file, or '' when it will yield its lines.

        One place decides, so "skipped" and "empty" can never drift apart again: `read_file`
        reports this string instead of returning '', and `unreadable_files` is how a caller
        counting grep hits learns its view of the repo had a hole in it."""
        try:
            size = os.path.getsize(absolute)
        except OSError as exc:
            return f'could not be opened: {exc.strerror or type(exc).__name__}'
        if size > MAX_FILE_BYTES:
            return f'{size} bytes, over the {MAX_FILE_BYTES}-byte cap on reading one file'
        if not os.access(absolute, os.R_OK):
            return 'could not be opened: Permission denied'
        return ''
