"""The project's own GitHub token for a request, and how GitHub's failures are worded."""

from ninja.errors import HttpError

from devtools.credresolve import github_token_for
from devtools.models import Project


def _github_token(project: Project) -> str:
    """The connected account's token, or the sentence saying it is missing."""
    token = github_token_for(project)
    if not token:
        raise HttpError(409, 'Connect GitHub for this project first.')
    return token


def _github_error_reason(exc) -> str:
    """Extract GitHub's human-readable reason from a GitHubError ('… 422 {json}')
    so the API returns a clean message instead of the raw status + JSON blob."""
    import json as _json
    import re

    raw = str(exc)
    m = re.search(r'\{.*\}', raw)
    if m:
        try:
            body = _json.loads(m.group(0))
            errs = body.get('errors') or []
            if errs:
                first = errs[0]
                reason = (
                    first
                    if isinstance(first, str)
                    else (first.get('message') or body.get('message') or raw)
                )
            else:
                reason = body.get('message') or raw
            return reason[:280]
        except Exception:
            pass
    return raw[:280]
