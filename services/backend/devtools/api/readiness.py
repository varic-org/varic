"""The setup checklist's one read, and the one undo it offers.

`GET /projects/{id}/readiness/` is polled by every open cloud project, so it carries an ETag
and answers an unchanged body with a 304. The body is `devtools/readiness.py`'s. A local
project is answered only where its folder is (`local_box.runs_here`); its hosted twin has
nothing to read and keeps the 409.
"""

import hashlib
import json

from django.http import HttpResponse, JsonResponse

from .. import api, local_box, readiness
from ..models import HostWork

router = api.router

LOCAL_HAS_NO_BOX = {
    'code': 'local_project',
    'detail': 'This project runs on this computer, so it does not use a worker.',
}


@router.get('/projects/{project_id}/readiness/')
def project_readiness(request, project_id: int):
    project = api.get_project_or_404(request, project_id)
    local = project.execution_mode == project.ExecutionMode.LOCAL
    if local and not local_box.runs_here(project):
        return JsonResponse(LOCAL_HAS_NO_BOX, status=409)
    body = json.dumps(readiness.readiness(project), sort_keys=True).encode()
    etag = '"' + hashlib.sha1(body).hexdigest() + '"'
    if request.headers.get('If-None-Match') == etag:
        res = HttpResponse(status=304)
    else:
        res = HttpResponse(body, content_type='application/json')
    res['ETag'] = etag
    res['Cache-Control'] = 'no-cache'
    return res


@router.delete('/projects/{project_id}/setup/queued/')
def cancel_queued_setup(request, project_id: int):
    """Take back a setup press no box has picked up. A running one is left alone: it has a
    box working on it, and stopping that is not what "Cancel" on a queued step means."""
    project = api.get_project_or_404(request, project_id)
    deleted, _ = HostWork.objects.filter(
        project=project, kind=HostWork.Kind.SETUP, state=HostWork.State.QUEUED
    ).delete()
    return {'cancelled': bool(deleted)}
