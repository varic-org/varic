"""Test server: start a check run, read it as it fills, stop it (R552–R554).

  POST …/projects/{id}/endpoint/checks/      start, for a project (owner only)
  POST …/workspaces/{id}/endpoint/checks/    start, for a workspace's server (any member)
  POST …/endpoint/checks/                    start, for the create wizard (no project yet)
  GET  …/endpoint/checks/catalog/            the checks, before any run
  GET  …/endpoint/checks/{run}/?after=N      the rows after N, and the roll-up once done
  POST …/endpoint/checks/{run}/cancel/       Stop

Every read and the Stop answer only the person who started the run (404 for anyone else):
the rows carry what their server said. The page POLLS the read route (every ~1.5 s): rows
land seconds to minutes apart, and a held stream would pin one of hosted's three sync
workers per watcher for nothing.
"""

import uuid

from credentials_core import checks

from .. import api, endpoint_checks
from ..schemas import EndpointCheckRunOut, EndpointChecksIn, EndpointChecksStartOut, EndpointTestIn

router = api.router


@router.post('/projects/{project_id}/endpoint/checks/', response=EndpointChecksStartOut)
def start_project_checks(request, project_id: int, data: EndpointChecksIn):
    """Start, or answer with the run already going on this connection. `stored` tests the
    saved connection on `model` and adds the result to it (D2)."""
    project = api.get_owned_project_or_404(request, project_id)
    run = endpoint_checks.start(
        request.user, project, data.base_url, data.token, data.model, stored=data.stored
    )
    return {'run_id': str(run.pk)}


@router.post('/workspaces/{workspace_id}/endpoint/checks/', response=EndpointChecksStartOut)
def start_workspace_checks(request, workspace_id: int, data: EndpointChecksIn):
    """The workspace's server (what projects with none of their own dial): any active member
    tests it, as any member manages it (`api/endpoint.py`), under this process's guard."""
    from .members import _workspace_member_or_403

    workspace = _workspace_member_or_403(request, workspace_id).workspace
    run = endpoint_checks.start(
        request.user, None, data.base_url, data.token, data.model, stored=data.stored,
        workspace=workspace,
    )  # fmt: skip
    return {'run_id': str(run.pk)}


@router.post('/endpoint/checks/', response=EndpointChecksStartOut)
def start_candidate_checks(request, data: EndpointTestIn):
    run = endpoint_checks.start(request.user, None, data.base_url, data.token, data.model)
    return {'run_id': str(run.pk)}


@router.get('/endpoint/checks/catalog/')
def checks_catalog(request):
    return {'checks': checks.catalog_rows()}


@router.get('/endpoint/checks/{uuid:run_id}/', response=EndpointCheckRunOut)
def read_checks(request, run_id: uuid.UUID, after: int = 0):
    return endpoint_checks.view(endpoint_checks.owned(request.user, run_id), after)


@router.post('/endpoint/checks/{uuid:run_id}/cancel/', response=EndpointCheckRunOut)
def cancel_checks(request, run_id: uuid.UUID):
    run = endpoint_checks.owned(request.user, run_id)
    endpoint_checks.cancel(run)
    run.refresh_from_db()
    return endpoint_checks.view(run)
