"""Where crop BYTES live. One seam, one filesystem implementation, one root constant.

THIS MODULE IS THE ENTIRE MIGRATION SURFACE FOR S3. The database stores a KEY — a short
relative path string like `4/bld_01J8.../as_1.9f3c2a1b.webp` — and nothing else. No bytes,
no absolute path. A relative key maps 1:1 onto an S3 object key, so moving to object
storage is: rewrite the four functions below against boto3, keep `key_for()` as it is, and
change nothing at any call site. An absolute path in a row would be a row that breaks the
day the mount moves; that is why the root appears in exactly ONE place — `root()`.

WHY NOT BYTEA (the ExtensionAsset docstring used to argue for it, and was wrong):
  * every `pg_dump` carries every crop, so backup and restore time grows with pixels that
    have nothing to do with the data anyone queries;
  * a bytea column cannot be streamed — reading one asset materialises the whole image in
    the web process before a single byte reaches the socket;
  * the primary database grows on a curve driven by screenshots, and the primary database
    is the expensive, hardest-to-scale thing we own.

WHY NOT THE SHAPE OF `devtools/twinstore.py`, the on-disk precedent this module was written
against (deleted 2026-09-20 with the preview feature it stored design twins for): its files
outlived the projects that made them — nothing deleted the tree when the project went, and a
DB CASCADE only ever claims rows. `extension_asset.py` registers a `post_delete` receiver so
the file dies with the row on every delete path. The precedent is gone; the lesson it taught
is the reason that receiver exists, so do not quietly drop it.

Django-light on purpose: bytes and strings in, bytes and file objects out, no ORM — the one
setting read is the root — so every branch is testable without a database.
"""

import os
import re
import secrets

from django.conf import settings

# THE ROOT. The only place a filesystem location is named. Overridable per deploy because
# dev mounts the volume at /opt and prod at /app — the same reason `TWIN_STORE_ROOT` was,
# before that store was deleted with preview (2026-09-20).
ROOT_ENV = 'VARIC_EXTENSION_ASSET_ROOT'
DEFAULT_ROOT = '/app/extension_assets'  # the hosted `settings.EXTENSION_ASSETS_ROOT`


# Read at call time, never captured at import — a test that sets the env var (or points it
# at a tmpdir) must be able to, and a module-level constant would freeze the first value.
def root() -> str:
    return os.environ.get(ROOT_ENV) or settings.EXTENSION_ASSETS_ROOT


_EXT = {'image/webp': 'webp', 'image/png': 'png', 'image/jpeg': 'jpg'}
# Key segments are built from client-minted ids (`build_id`, `asset_id`), so they are
# scrubbed to an alphabet that cannot traverse, cannot be absolute, and cannot be empty.
# NO DOT in the alphabet — the only dots in a key are the two this module puts there
# (`asset.nonce.ext`), which is what makes `..` unconstructible from any input rather than
# merely unlikely.
_UNSAFE = re.compile(r'[^A-Za-z0-9_-]')
# What a key is ALLOWED to look like coming back out of the database. `open()`/`delete()`
# take a key from a row, and a row is only as trustworthy as whatever last wrote it.
_KEY_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/-]{0,398}\Z')


class AssetStoreError(Exception):
    """The file could not be written or read. The caller turns it into a 5xx or a 400 —
    never a bare traceback, because an out-of-space disk is an operational fact, not a bug
    in the request."""


def key_for(owner_id: int, asset_id: str, media_type: str) -> str:
    """The storage key for one crop. `u<owner>/asset.ext`.

    SHARDED BY OWNER, and that is a change forced by upload-first. It used to be
    `project/build/asset` — the shape of every question anyone asks of the data ("what does
    this build hold", "drop this tenant") — but neither level is KNOWABLE when the bytes
    arrive: the project is resolved from the packet's origin, and the packet has not been
    sent yet. The uploader is the only fact available, so it is the only honest prefix.
    Project and build are recorded on the ROW at ingest, where those questions are answered
    by a query rather than by a path. On S3 this is still a perfectly good object key.

    NO NONCE ANY MORE, because `asset_id` is now server-minted and unguessable in its own
    right (`mint_asset_id`); a nonce on top of a random name is ceremony. The old id was
    client-minted and predictable, which is what the nonce defended against. Key secrecy was
    never the authorization anyway — a store that hands out bytes to whoever knows a path is
    one misconfigured bucket away from being public.

    The extension comes from the SNIFFED media type — what the bytes ARE, never what the
    request called them — so the name on disk cannot disagree with the served type.
    """
    ext = _EXT.get(media_type, 'bin')
    return '/'.join((f'u{int(owner_id)}', f'{_safe(asset_id, "asset")}.{ext}'))


def mint_asset_id() -> str:
    """The name the STORE gives these bytes.

    The client used to name the asset and declare it in the packet, so the server held a
    promise it had to reconcile — and `pending_upload` was the word for "this name might
    refer to nothing". Naming here instead makes an id in a packet PROOF the pixels exist.
    Random rather than sequential: it appears in URLs served on our own origin.
    """
    return f'as_{secrets.token_urlsafe(18)}'


def _safe(value: str, fallback: str) -> str:
    cleaned = _UNSAFE.sub('_', str(value or ''))[:120]
    return cleaned or fallback


def _path(key: str) -> str:
    if not _KEY_RE.match(key or '') or '..' in key:
        raise AssetStoreError(f'Refusing to touch a malformed asset key: {key!r}')
    return os.path.join(root(), key)


def put(key: str, data: bytes) -> None:
    """Write the bytes at `key`, overwriting. Atomic: a temp file in the same directory
    renamed over the target, so a reader never sees a half-written image and a crash never
    leaves a truncated one under a key the database believes in."""
    path = _path(key)
    tmp = f'{path}.{secrets.token_hex(4)}.part'
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, 'wb') as fh:
            fh.write(data)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise AssetStoreError(f'Could not store the image bytes: {exc}') from exc


def open_stream(key: str):
    """An open binary file object for `key`, for streaming to the client. Raises
    AssetStoreError when the file is gone — a row pointing at a missing file is a 404 to
    the caller, never a 500."""
    try:
        return open(_path(key), 'rb')
    except OSError as exc:
        raise AssetStoreError(f'The stored image is unreadable: {exc}') from exc


def exists(key: str) -> bool:
    try:
        return os.path.isfile(_path(key))
    except AssetStoreError:
        return False


def delete(key: str) -> None:
    """Remove `key`. Never raises: deletion runs from a `post_delete` receiver and from the
    orphan-cleanup path, and in both an already-absent file is the outcome we wanted."""
    if not key:
        return
    try:
        os.unlink(_path(key))
    except (OSError, AssetStoreError):
        pass
