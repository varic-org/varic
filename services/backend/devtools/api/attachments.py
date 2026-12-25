"""Chat attachment download and voice transcription.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

import io
import re
import threading

from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from ninja.errors import HttpError

from .. import api, chat_store, conversation_access
from ..api import _voice_token_auth, devtools_auth
from ..api import conversations as api_conversations
from ..models import DevToolsAttachment, WorkspaceMembership
from ..schemas import TranscribeOut

router = api.router


# Only these render INLINE with the type the uploader claimed. Everything else is
# served as an opaque download, because this route answers on the app's own origin:
# echoing a user-chosen `text/html` back would be stored XSS against every other
# member of the workspace. SVG is deliberately absent — it is a script container.
_INLINE_IMAGE_TYPES = frozenset(
    {
        'image/png',
        'image/jpeg',
        'image/gif',
        'image/webp',
        'image/bmp',
    }
)


_SAFE_FILENAME = re.compile(r'[^A-Za-z0-9._ -]')


def _member(user, workspace_id) -> bool:
    return WorkspaceMembership.objects.filter(
        workspace_id=workspace_id, user=user, status=WorkspaceMembership.Status.ACTIVE
    ).exists()


@router.get('/attachments/{attachment_id}/', response=None)
def get_attachment(request, attachment_id: str, project_id: int | None = None):
    """Serve one chat attachment's bytes to whoever may read its chat (R560): a member of its
    workspace, and its author unless the chat is shared. With `project_id` the lookup stays
    inside that project; a workspace chat's attachment has none. An id the caller may not
    read 404s rather than announcing it exists."""
    scope = {'project': api.get_project_or_404(request, project_id)} if project_id else {}
    try:
        att = DevToolsAttachment.objects.select_related('conversation', 'message').get(
            id=attachment_id, **scope
        )
    except (DevToolsAttachment.DoesNotExist, DjangoValidationError, ValueError):
        raise HttpError(404, 'Attachment not found')
    conv = att.conversation
    if not project_id and not _member(request.user, conv.workspace_id):
        raise HttpError(404, 'Attachment not found')
    conversation_access.conversation_or_404(
        request.user, conv.id, project=conv.project, workspace=conv.workspace
    )
    if att.message is not None and api_conversations.hidden(request.user, conv, [att.message]):
        raise HttpError(404, 'Attachment not found')
    try:
        # Whichever store this row uses (`bytes_out` is the one reader). A key whose file
        # is gone is NOT FOUND, never a 500: the row is a pointer, and a pointer into
        # nothing is the same answer to the client as an id that never existed.
        data = att.bytes_out()
    except chat_store.ChatStoreError:
        raise HttpError(404, 'Attachment not found')
    inline = att.kind == DevToolsAttachment.Kind.IMAGE and att.media_type in _INLINE_IMAGE_TYPES
    filename = _SAFE_FILENAME.sub('_', att.name or str(att.id))[:120]
    response = HttpResponse(
        data,
        content_type=att.media_type if inline else 'application/octet-stream',
    )
    response['Content-Disposition'] = (
        f'{"inline" if inline else "attachment"}; filename="{filename}"'
    )
    response['X-Content-Type-Options'] = 'nosniff'
    return response


# ── Voice transcription (faster-whisper) ─────────────────────────────────────
# Loaded ONCE, lazily, on the first transcribe call — WhisperModel('base.en') is
# ~145MB and fetched from HuggingFace on first use (pre-baked in Dockerfile.prod).
# The desktop profile keeps it under its data dir (`WHISPER_MODEL_DIR`), and the app
# does not ship the speech package yet: without it the route says so (`NO_VOICE`).
_whisper_model = None

NO_VOICE = (
    'Voice input is not installed in this copy of Varic, so nothing was transcribed. '
    'Type the message instead.'
)
NO_MODEL = (
    'Voice input could not load its speech model, so nothing was transcribed. It is '
    'downloaded the first time: connect to the internet and try again, or type the message.'
)


_whisper_lock = threading.Lock()


def _get_whisper_model():
    # Double-checked lock: under a threaded worker, concurrent first-requests must not
    # each construct the ~145MB model. Converges to one instance per process.
    global _whisper_model
    if _whisper_model is None:
        with _whisper_lock:
            if _whisper_model is None:
                from faster_whisper import WhisperModel

                root = getattr(settings, 'WHISPER_MODEL_DIR', None)
                where = {'download_root': root} if root else {}
                _whisper_model = WhisperModel('base.en', device='cpu', compute_type='int8', **where)
    return _whisper_model


# Auth = varic.ai session (web, logged in) OR the shared X-Voice-Token header (desktop, no session).
@router.post('/transcribe/', response=TranscribeOut, auth=[devtools_auth, _voice_token_auth])
def transcribe(request):
    # The blob is POSTed as the raw request body (Content-Type: audio/webm), NOT
    # multipart — read request.body directly (avoids the python-multipart dep).
    try:
        audio = request.body
    except RequestDataTooBig:
        raise HttpError(413, 'Recording too long — keep voice notes under a couple of minutes.')
    if not audio:
        raise HttpError(400, 'no audio')
    # The desktop profile is the one that says where the model is kept. Hosted bakes the
    # package and the model into its image, and keeps the one answer it always gave.
    desktop = bool(getattr(settings, 'WHISPER_MODEL_DIR', None))
    try:
        try:
            model = api._get_whisper_model()
        except ImportError:
            if not desktop:
                raise
            raise HttpError(503, NO_VOICE)
        except Exception:
            if not desktop:
                raise
            # Not the recording's fault: the model is fetched on first use and this is
            # that fetch (or the load) failing. Said in a sentence; the reason is logged.
            api.logger.exception('the speech model could not be loaded')
            raise HttpError(503, NO_MODEL)
        segments, _info = model.transcribe(io.BytesIO(audio))
        text = ''.join(seg.text for seg in segments).strip()
        return TranscribeOut(text=text)
    except HttpError:
        raise
    except Exception:
        api.logger.exception('transcribe failed')
        raise HttpError(500, 'Transcription failed')
