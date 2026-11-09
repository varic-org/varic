"""read_file's half of a ref read, and the file tree's: bytes and paths out of a ref.

`normalise_path` (structural containment), `blob`/`read_text` (a bounded
`git show`), and `tree_paths`/`dir_exists` (`git ls-tree`). Kinds, never sentences —
the wording lives in `tools`, which knows which tree it asked about.
"""

import subprocess

from .ns import refscope

#: Bytes sampled from a blob's head to decide text-vs-binary — the same NUL-byte heuristic
#: (and the same sample size) as `fileclass.looks_like_text`, applied to bytes we already hold
#: instead of to a file on disk.
_SNIFF_BYTES = 8192

#: A ref read holds the blob in memory, so the read is bounded here as well as by the caller's
#: own truncation limit. Generous — it only has to stop a committed 200 MB artifact from
#: becoming a resident string.
_MAX_BLOB_BYTES = 8 * 1024 * 1024


# ── path handling ────────────────────────────────────────────────────────────


def normalise_path(path):
    """`(clean_relative_path, error_reason)` for a model-supplied path inside a ref.

    Containment on a ref is structural — `git show <ref>:../x` simply has nothing to resolve —
    but a traversal attempt is still told it traversed rather than told the file is missing,
    because those are different facts and the caller's wording depends on which one it is.
    """
    raw = (path or '').strip().replace('\\', '/')
    if not raw:
        return '', 'no path was given'
    if raw.startswith('/'):
        return '', 'the path is absolute; give a path relative to the project root'
    parts = []
    for part in raw.split('/'):
        if part in ('', '.'):
            continue
        if part == '..':
            return '', 'the path escapes the project root and is not allowed'
        parts.append(part)
    if not parts:
        return '', 'no path was given'
    return '/'.join(parts), ''


# ── read_file's half ─────────────────────────────────────────────────────────


def blob(scope, path, max_bytes):
    """Read `path` out of `scope.ref`. Returns `(kind, payload)`:

        ('ok',      (raw_bytes, true_size))   at most `max_bytes` of content
        ('missing', '')                       nothing at that path ON THIS REF
        ('tree',    '')                       a directory, not a file
        ('binary',  '')                       NUL in the head, or a binary extension
        ('escape',  reason)                   the path was refused before git saw it
        ('error',   detail)                   git itself failed

    Kinds, not sentences: 'missing' on a branch and 'missing' in a checkout deserve different
    wording, and the caller is the one that knows which tree it asked about.
    """
    clean, why = refscope.normalise_path(path)
    if why:
        return 'escape', why

    rc, out, err = refscope._git_read(
        scope.repo_path, ['cat-file', '-t', f'{scope.read_ref}:{clean}']
    )
    if rc != 0:
        # git says "does not exist in <ref>" for a genuinely absent path and something else
        # for a broken repo. Only the first is a fact about the file.
        if 'does not exist' in err or 'exists on disk, but not in' in err:
            return 'missing', ''
        return 'error', err.strip() or f'git cat-file failed (exit {rc})'
    kind = out.decode('utf-8', 'replace').strip()
    if kind == 'tree':
        return 'tree', ''
    if kind != 'blob':
        return 'missing', ''

    size = 0
    rc, out, _ = refscope._git_read(
        scope.repo_path, ['cat-file', '-s', f'{scope.read_ref}:{clean}']
    )
    if rc == 0:
        try:
            size = int(out.decode('ascii', 'replace').strip())
        except ValueError:
            size = 0

    raw, err = refscope._show_bounded(scope, clean, min(max_bytes, refscope._MAX_BLOB_BYTES))
    if raw is None:
        return 'error', err
    if refscope._looks_binary(clean, raw):
        return 'binary', ''
    return 'ok', (raw, size or len(raw))


def _show_bounded(scope, clean, limit):
    """`git show <ref>:<path>`, reading at most `limit` bytes and then killing the pipe — so
    a committed 200 MB blob costs one buffer, not one resident copy."""
    argv = refscope._git_argv(scope.repo_path, ['show', f'{scope.read_ref}:{clean}'])
    try:
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            env=refscope._git_env(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, repr(exc)
    try:
        raw = proc.stdout.read(limit)
    except OSError as exc:
        raw = b''
        err = repr(exc)
    else:
        err = ''
    finally:
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass
        for pipe in (proc.stdout, proc.stderr):
            try:
                pipe.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass
    if err:
        return None, err
    return raw, ''


def _looks_binary(clean, raw):
    """`fileclass.looks_like_text` inverted, on bytes we already hold rather than on a file."""
    from ..runtime.fileclass import NOISE_FILENAMES, is_binary_extension

    name = clean.rsplit('/', 1)[-1]
    if name in NOISE_FILENAMES or is_binary_extension(clean):
        return True
    return b'\x00' in raw[: refscope._SNIFF_BYTES]


def read_text(scope, path, max_bytes):
    """`blob` decoded — `(kind, text, true_size)`.

    For 'ok', `text` is the content and `true_size` the blob's real byte size (which may
    exceed what was read, so the caller can say "truncated" honestly). For every other kind
    `text` carries the refusal DETAIL, not content — 'escape' and 'error' have one, the rest
    are self-explaining from the kind alone.
    """
    kind, payload = refscope.blob(scope, path, max_bytes)
    if kind != 'ok':
        return kind, (payload if isinstance(payload, str) else ''), 0
    raw, size = payload
    return 'ok', raw.decode('utf-8', 'replace'), size


# ── the file tree's half ─────────────────────────────────────────────────────


def tree_paths(scope):
    """Every path committed on the ref, or None if git could not list it.

    NUL-separated, so a path containing a newline or a quote is a path, not a parse bug.
    """
    rc, out, _ = refscope._git_read(
        scope.repo_path, ['ls-tree', '-r', '--name-only', '-z', scope.read_ref]
    )
    if rc != 0:
        return None
    return [p for p in out.decode('utf-8', 'replace').split('\0') if p]


def dir_exists(scope, clean):
    """True if `clean` is a directory on the ref. `ls-tree -d` prints nothing (exit 0) for a
    path that is not there, so emptiness is the answer — not the exit code."""
    rc, out, _ = refscope._git_read(
        scope.repo_path, ['ls-tree', '-d', '--name-only', '-z', scope.read_ref, '--', clean]
    )
    return rc == 0 and bool(out.strip(b'\0').strip())
