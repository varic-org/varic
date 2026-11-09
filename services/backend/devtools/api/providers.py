"""`GET /providers/`: the provider registry (`devtools/providers.py`) as one scope sees it --
`?workspace_id`, `?project_id`, or `?local=true|false` for a project not yet created; none of
them is the registry itself.

`router` IS api.py's router, so this route registers on import (`api/__init__.py`'s tail).
"""

from .. import api, providers
from .members import _workspace_member_or_403

router = api.router


@router.get('/providers/')
def list_providers(
    request,
    workspace_id: int | None = None,
    project_id: int | None = None,
    local: bool | None = None,
):
    if project_id is not None:
        return providers.view(project=api.get_project_or_404(request, project_id))
    if workspace_id is not None:
        return providers.view(workspace=_workspace_member_or_403(request, workspace_id).workspace)
    return providers.view(local=local)
