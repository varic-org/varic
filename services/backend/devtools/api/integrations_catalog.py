"""Integrations › the catalog: which database engines and MCP presets this plane serves.

An `api.py` sibling — `router` IS api.py's router, so this route registers on import.

The answer is `integrations.catalog.describe()`, the one function both planes call, so the
Integrations tab's engine picker and preset cards are never a hand-kept list in TypeScript
that drifts from the connectors that actually run. The shape is one folder, one file per
connector, and the UI offers what it finds. The orchestrator serves the same shape
at the same path (`orchestrator/web_integrations.py`) for its local projects and proxies
here for cloud ones.
"""

from integrations.catalog import describe

from .. import api
from ..api import router


@router.get('/projects/{project_id}/integrations/catalog/')
def integrations_catalog(request, project_id: int):
    """Membership is checked (`get_project_or_404`) even though nothing here reads the
    project — the answer is the same for every project — because a route that skips the
    check teaches the next person that this router's routes sometimes do not need one."""
    api.get_project_or_404(request, project_id)
    return describe()


@router.get('/workspaces/{workspace_id}/integrations/catalog/')
def workspace_integrations_catalog(request, workspace_id: int):
    """The same answer for the workspace's Integrations page, for its members."""
    from .projects import _active_workspace_or_403

    _active_workspace_or_403(request, workspace_id)
    return describe()
