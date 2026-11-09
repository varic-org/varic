"""Settings › Naming: the server-rendered dry-run behind the two template fields.

An `api.py` sibling — `router` IS api.py's router, so this route registers on import.

WHY A SERVER ENDPOINT AND NOT A TS FUNCTION. The pane needs to show what a template will
actually produce, and the only honest source of that is the code that mints. There are
already two hand-kept copies of these rules (`devtools/branch_naming.py` and its
orchestrator mirror) because neither plane can import the other; a browser-side third would
be the one copy that is never exercised by a real mint and is therefore the first to drift
— and a preview that disagrees with the mint is worse than no preview at all. So the pane
hardcodes no template, no variable list and no default: it asks.

The orchestrator serves the same shape at the same path (`orchestrator/web_naming.py`).
Shipping only this one would leave the desktop pane permanently in "preview unavailable" —
degraded on paper, a cloud-only feature in practice.
"""

from .. import api, branch_naming_preview
from ..api import router
from ..schemas import NamingPreviewIn


@router.post('/projects/{project_id}/naming/preview/')
def naming_preview(request, payload: NamingPreviewIn, project_id: int):
    """Render both templates against the fixed sample. Never writes anything.

    Membership is checked (`get_project_or_404`) even though nothing here reads the project
    — the response is the same for every project — because a route that skips the check
    teaches the next person that this router's routes sometimes do not need one.

    An invalid template is NOT an error status: the pane shows the message under the field
    while the user keeps typing, and `naming_preview` returns it as `branch.detail` /
    `pr_title.detail`. The 422 belongs to the SAVE, where a decision is being made.
    """
    api.get_project_or_404(request, project_id)
    return branch_naming_preview.naming_preview(payload.branch_template, payload.pr_title_template)
