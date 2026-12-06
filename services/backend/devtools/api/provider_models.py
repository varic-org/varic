"""A live-catalog provider's models (`devtools/provider_models.py`): `GET
/providers/{id}/models/`, what it serves now, and `GET /providers/{id}/used/`, what a
workspace ran work on. A provider whose models the catalog lists has neither (404).

`router` IS api.py's router, so these routes register on import (`api/__init__.py`'s tail).
"""

from ninja.errors import HttpError

from .. import api, provider_models
from ..models import WorkspaceMembership

router = api.router


def _live_or_404(provider: str) -> None:
    if not provider_models.live(provider):
        raise HttpError(404, 'This provider has no live model list.')


@router.get('/providers/{provider}/models/')
def provider_model_list(request, provider: str):
    """The whole list, once: the picker filters it as the user types."""
    _live_or_404(provider)
    return provider_models.listing(provider)


@router.get('/providers/{provider}/used/')
def provider_models_used(
    request, provider: str, workspace_id: int | None = None, project_id: int | None = None
):
    """`?project_id` (its workspace) or `?workspace_id`; a workspace the caller is no active
    member of reads as not found."""
    _live_or_404(provider)
    if project_id is not None:
        workspace = api.get_project_or_404(request, project_id).workspace
    else:
        member = WorkspaceMembership.objects.filter(
            workspace_id=workspace_id, user=request.user, status=WorkspaceMembership.Status.ACTIVE
        ).select_related('workspace').first()  # fmt: skip
        if member is None:
            raise HttpError(404, 'Workspace not found')
        workspace = member.workspace
    return {'models': provider_models.used(workspace, provider)}
