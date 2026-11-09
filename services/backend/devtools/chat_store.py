"""Where a chat attachment's BYTES live on the cloud plane — one root, one key shape.

THE DESKTOP HAS DONE THIS SINCE F12 and the cloud did not: `orchestrator/conversations.py`
writes an attachment's bytes to a file under the project data dir and keeps path + metadata
in the row, while this plane kept them in a `bytea` column. Phase 4 needs a place to put
the files a TURN writes (`llm_core.outputs`), and Phase 5 needs the same place for the files
a PERSON uploads, so the store is built once, here, in a shape both use (plan §4, "Cloud
attachments storage on disk, DB row = path + metadata").

SHAPED ON `devtools/extension/asset_store.py`, deliberately and to its letter, because that
module is this repo's settled answer to the same question and it records why bytea lost:
every `pg_dump` carries every attachment, a bytea column cannot be streamed, and the primary
database ends up growing on a curve driven by files nobody queries. Same answers here:

  * the ROW holds a short RELATIVE key (`p<project>/<uuid>`), never an absolute path — an
    absolute path in a row breaks the day the mount moves, and a relative key IS an S3
    object key, so the move to object storage rewrites this file and nothing else;
  * the root appears in exactly ONE place (`root()`), read at call time so a test can point
    it at a tmpdir;
  * the file dies with the row, through a `post_delete` receiver on the model — a DB CASCADE
    claims rows and never bytes, which is the defect `twinstore` had (deleted 2026-09-20).

WHERE IT DIFFERS from `asset_store`, and why: the key carries no extension, because a chat
attachment's name and type are the person's or the model's and the served type comes off the
ROW, never off the filename; and the root is a SETTING rather than an env var, because that
is how the contract that comes next reads it (`test_chat_attachments_upload` overrides
`settings.CHAT_ATTACHMENTS_ROOT`). The setting itself takes its default from the environment.

Django-light: bytes and strings in, bytes and file objects out, no ORM, so every branch is
testable without a database.

Tests: `devtools/tests/test_chat_store.py`.
Run: infra/scripts/backend_tests.sh devtools.tests.test_chat_store
"""

import os
import re
import secrets
import uuid

from django.conf import settings

#: Where the bytes go when nothing says otherwise. `/opt/chat-attachments` matches the
#: volume the compose files mount for every service that touches them, exactly as
#: `/opt/extension-assets` does.
DEFAULT_ROOT = '/opt/chat-attachments'

#: What a key is allowed to look like coming back OUT of the database: a row is only as
#: trustworthy as whatever last wrote it. No dot in the alphabet's first position and `..`
#: refused outright, so traversal is unconstructible rather than merely unlikely.
_KEY_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/-]{0,398}\Z')


class ChatStoreError(Exception):
    """The file could not be written or read. The caller turns it into a 4xx/5xx or an
    account row — never a bare traceback, because a full disk is an operational fact.

    `strerror` is the OS's own reason with NO PATH in it, which is what
    `llm_core.outputs.store_failure` puts in front of a person: the box's mount point is
    about us, and "No space left on device" is about their download.
    """

    def __init__(self, message, strerror=''):
        super().__init__(message)
        self.strerror = strerror or message


def root() -> str:
    """The one place a filesystem location is named. Read at CALL time, never captured at
    import: `override_settings` must be able to move it, and a module-level constant would
    freeze whatever the first import saw."""
    return getattr(settings, 'CHAT_ATTACHMENTS_ROOT', None) or DEFAULT_ROOT


def key_for(project_id, attachment_id=None, workspace_id=None) -> str:
    """The storage key for one attachment: `p<project>/<id>`, or `w<workspace>/<id>` for a
    chat with no project (the workspace AI Chat).

    SHARDED BY PROJECT, because that is the shape of every question anyone asks of these
    bytes — what does this project hold, drop this project — and unlike the extension's
    crops the project IS known at write time. The id is server-minted and unguessable, which
    is what keeps it out of a guessable URL space; key secrecy was never the authorization
    (that is `Project.access_q` on the serve route).
    """
    ident = str(attachment_id or uuid.uuid4())
    shard = f'p{int(project_id)}' if project_id is not None else f'w{int(workspace_id)}'
    return f'{shard}/{_safe(ident)}'


def put(key: str, data: bytes) -> None:
    """Write the bytes at `key`, overwriting. ATOMIC — a temp file in the same directory
    renamed over the target — so a reader never sees a half-written file and a crash never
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
        raise ChatStoreError(f'Could not store the file: {exc}', _why(exc)) from exc


def read(key: str) -> bytes:
    """The stored bytes. Raises `ChatStoreError` when the file is gone — a row pointing at
    a missing file is a 404 to the caller, never a 500."""
    try:
        with open(_path(key), 'rb') as fh:
            return fh.read()
    except OSError as exc:
        raise ChatStoreError(f'The stored file is unreadable: {exc}', _why(exc)) from exc


def exists(key: str) -> bool:
    try:
        return os.path.isfile(_path(key))
    except ChatStoreError:
        return False


def delete(key: str) -> None:
    """Remove `key`. NEVER raises: this runs from a `post_delete` receiver, where an
    already-absent file is the outcome we wanted."""
    if not key:
        return
    try:
        os.unlink(_path(key))
    except (OSError, ChatStoreError):
        pass


def _why(exc) -> str:
    """The OS's reason with no path in it — `strerror`, or the type when it has none."""
    return getattr(exc, 'strerror', '') or type(exc).__name__


def _safe(value: str) -> str:
    cleaned = re.sub(r'[^A-Za-z0-9_-]', '_', str(value or ''))[:120]
    return cleaned or 'file'


def _path(key: str) -> str:
    if not _KEY_RE.match(key or '') or '..' in key:
        raise ChatStoreError(f'Refusing to touch a malformed storage key: {key!r}')
    return os.path.join(root(), key)
