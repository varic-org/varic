"""In-app feedback.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from ninja.errors import HttpError

from core import background

from .. import api, feedback_forward
from ..api import _voice_token_auth, devtools_auth
from ..models import Feedback
from ..schemas import FeedbackCreate, FeedbackOut, FeedbackPatch
from ..tasks import forward_feedback

router = api.router


# ── In-app feedback ──────────────────────────────────────────────────────────
VALID_FEEDBACK_TYPES = {'issue', 'idea', 'improvement'}


VALID_FEEDBACK_STATUSES = {'open', 'in_progress', 'fixed', 'wontfix'}


# Hard cap on the base64(gzip) log blob. ~2.8MB stays safely under Django's raised
# DATA_UPLOAD_MAX_MEMORY_SIZE (settings.py) so the request body parses before ninja.
FEEDBACK_LOGS_MAX_CHARS = 2_800_000


def _feedback_out(fb) -> FeedbackOut:
    return FeedbackOut(
        id=fb.id,
        type=fb.type,
        body=fb.body,
        status=fb.status,
        source=fb.source,
        app_version=fb.app_version,
        page=fb.page,
        resolution_note=fb.resolution_note,
        has_logs=bool(fb.logs),
        submitted_by=fb.submitted_by.username if fb.submitted_by else None,
        created_at=fb.created_at.isoformat(),
        updated_at=fb.updated_at.isoformat(),
    )


# Auth = session (web, logged in) OR the shared X-Voice-Token (desktop, no varic.ai session).
@router.post('/feedback/', response=FeedbackOut, auth=[devtools_auth, _voice_token_auth])
def create_feedback(request, data: FeedbackCreate):
    """Any signed-in user (or token-bearing desktop) submits their own feedback."""
    body = data.body.strip()
    if not body:
        raise HttpError(400, 'Feedback cannot be empty.')
    logs = data.logs or None
    if logs is not None and len(logs) > FEEDBACK_LOGS_MAX_CHARS:
        raise HttpError(422, 'Attached logs are too large.')
    fb = Feedback.objects.create(
        type=data.type if data.type in VALID_FEEDBACK_TYPES else 'issue',
        body=body[:5000],
        source=data.source[:20],
        app_version=data.app_version[:40],
        page=data.page[:200],
        logs=logs,
        submitted_by=request.user if request.user.is_authenticated else None,
        forward_state=feedback_forward.PENDING if feedback_forward.url() else '',
    )
    if fb.forward_state:
        background.submit(forward_feedback)
    return _feedback_out(fb)


@router.get('/feedback/', response=list[FeedbackOut])
def list_feedback(request, status: str | None = None):
    """Staff-only: powers the personal /sync-feedback pull."""
    if not request.user.is_staff:
        raise HttpError(403, 'Staff only.')
    qs = Feedback.objects.all()
    if status:
        qs = qs.filter(status=status)
    return [_feedback_out(fb) for fb in qs]


@router.get('/feedback/{feedback_id}/logs/')
def get_feedback_logs(request, feedback_id: int):
    """Staff-only: fetch the raw base64(gzip) log bundle for one feedback item. Kept
    OUT of the list/create responses (blob) — /sync-feedback pulls it per-item, gunzips,
    and writes docs/feedback-logs/FB-<id>.log locally."""
    if not request.user.is_staff:
        raise HttpError(403, 'Staff only.')
    fb = Feedback.objects.filter(id=feedback_id).first()
    if fb is None:
        raise HttpError(404, 'Feedback not found.')
    return {'id': fb.id, 'logs': fb.logs or ''}


@router.patch('/feedback/{feedback_id}/', response=FeedbackOut)
def update_feedback(request, feedback_id: int, data: FeedbackPatch):
    """Staff-only: powers the /sync-feedback push (mark fixed/wontfix + resolution note)."""
    if not request.user.is_staff:
        raise HttpError(403, 'Staff only.')
    fb = Feedback.objects.filter(id=feedback_id).first()
    if fb is None:
        raise HttpError(404, 'Feedback not found.')
    if data.status is not None:
        if data.status not in VALID_FEEDBACK_STATUSES:
            raise HttpError(400, 'Invalid status.')
        fb.status = data.status
    if data.resolution_note is not None:
        fb.resolution_note = data.resolution_note
    fb.save()
    return _feedback_out(fb)
