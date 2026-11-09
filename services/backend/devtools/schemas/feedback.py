"""In-app feedback.

Moved verbatim out of devtools/api/__init__.py; re-exported from devtools.schemas.
"""

from ninja import Schema


class FeedbackCreate(Schema):
    type: str
    body: str
    source: str = ''
    app_version: str = ''
    page: str = ''
    logs: str | None = None  # base64(gzip) app-log bundle (desktop "Send logs")


class FeedbackPatch(Schema):
    status: str | None = None
    resolution_note: str | None = None


class FeedbackOut(Schema):
    id: int
    type: str
    body: str
    status: str
    source: str
    app_version: str
    page: str
    resolution_note: str
    has_logs: bool = False  # the log blob itself is fetched separately (never in list/create)
    submitted_by: str | None = None
    created_at: str
    updated_at: str
