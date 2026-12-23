"""The rulebook a ticket run is handed, runner-facing.

`router` IS api.py's router, so this route registers on import; api.py imports the split
modules last, and that import order is the route-registration order.
"""

from django.http import HttpResponse

from .. import api
from ..api import RunnerTokenAuth
from ..models import ProjectRulebook
from ..schemas import RunnerRulebookOut

router = api.router


@router.get('/runner/rulebook/', auth=RunnerTokenAuth(), response=RunnerRulebookOut)
def runner_rulebook(request, response: HttpResponse):
    """Rendered CODEBASE_RULEBOOK.md export for the project tied to the runner token.
    Project is derived SOLELY from the token — no project_id param. Null-safe: a project
    with no rulebook (or no rules) returns an empty export so the runner writes nothing.
    The blob is served out-of-band (NOT on the claim payload, which holds an advisory lock)."""
    from ..rulebook import render_rulebook

    response['Cache-Control'] = 'no-store'
    rb = ProjectRulebook.objects.filter(project=request.auth.project).first()
    if rb is None:
        return RunnerRulebookOut()
    if rb.export_cache is not None and rb.export_hash:
        text, digest = rb.export_cache, rb.export_hash
    else:
        text, digest = render_rulebook(rb)
    return RunnerRulebookOut(
        export=text,
        export_hash=digest,
        scan_state=rb.scan_state,
        last_scan_commit=rb.last_scan_commit or '',
        responsive_profile=rb.responsive_profile,  # structured profile for the runner's idiom gate
    )
