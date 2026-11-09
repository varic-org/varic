"""Your server: connect one from a CLOUD project, and never hand the key — or the URL — back.

The cloud half of the `endpoint` credential, mirroring `orchestrator/web_endpoint.py` route
for route and sentence for sentence, because the SPA is compiled once and shipped to both.

  PUT  …/endpoint/        stores, standing on a finished Test server run it adopts.
  GET  …/endpoint/        says whether a connection is set, which host, which models —
                          never the key, and never the address as typed.
  DELETE …/endpoint/      clears the connection. Clearing is its own gesture, not a blank
                          field on a write, so "leave this alone" and "take it off" cannot
                          be spelled the same way.

WHAT IS DIFFERENT HERE, AND IT IS THE WHOLE POINT OF THE PLANE. A local project probing
`http://localhost:11434` is a laptop reaching its own port — it touches nothing it was not
already holding. The identical string arriving here is a varic server being told to fetch a
URL only varic can see: the metadata endpoint at 169.254.169.254, a neighbour's admin port,
the database. That is an SSRF surface the product has nowhere else, and the whole of it is
`credentials_core.urlguard` reached through the CLOUD kind — https required, loopback,
link-local, RFC1918 and CGNAT refused against every address the hostname RESOLVES to, and no
redirect followed, because a 302 is a second address nobody judged.

SO THE KIND IS THE PROBER'S, NOT THE PROJECT'S. An earlier cut derived it from
`project.execution_mode`, reasoning that this plane also serves LOCAL-mode projects whose
ordinary address is loopback. That was an SSRF hole: the process dialling is always THIS one,
`execution_mode` is client-set, and any signed-in user could have aimed varic's backend at an
internal address. `endpoint_checks.kind_for` carries the reasoning: the cloud kind, unless
the project runs on the machine this backend runs on.

Testing is Test server (`api/endpoint_checks.py`). THE SAVE ADOPTS ITS RUN
(`endpoint_checks.adopt`). A client that skipped Test — a script, a tab open across a deploy
— has no run to stand on and is refused with "test first", and the guard is re-run on every
save, so nobody stores an address it refuses.
"""

from urllib.parse import urlparse

from credentials_core import urlguard
from credentials_core.checks import readiness

from .. import api, endpoint_checks, endpoint_keep, team_pass
from ..credresolve import use_own_keys
from ..harness.autopick import after_connect
from ..models import ProjectCredential, WorkspaceCredential
from ..schemas import EndpointStatusOut, EndpointWriteIn
from .members import _workspace_member_or_403

router = api.router


def _host_of(base_url: str) -> str:
    """`scheme://host[:port]` — the part of an address that is safe to publish.

    THE USERINFO IS THE WHOLE REASON THIS EXISTS. `https://user:tok@box:8080/v1` is a legal
    thing to paste into an address field, and echoing it back would serve a secret out of the
    one field on this route that is not supposed to hold one. The path goes too: it is not
    secret, but it is not the host either, and a read that answers "which server" should
    answer exactly that.
    """
    parsed = urlparse((base_url or '').strip())
    if not parsed.hostname:
        return ''
    port = f':{parsed.port}' if parsed.port else ''
    # An IPv6 literal keeps its brackets, or `http://::1:8000` names no host anyone can parse.
    host = f'[{parsed.hostname}]' if ':' in parsed.hostname else parsed.hostname
    return f'{parsed.scheme}://{host}{port}'


def _stored(project) -> dict:
    """The connection as held, or {} — including for a project with no credential row at all,
    which after the credential consolidation is what a project created through Integrations
    looks like."""
    credential = getattr(project, 'credential', None)
    return credential.endpoint if credential is not None else {}


def _status_out(stored: dict) -> EndpointStatusOut:
    """What a read may say. PRESENCE AND NON-SECRETS ONLY, `CredentialStatusOut`'s rule.

    `connected` is the ADDRESS, not the key: a keyless llama-server is a fully connected
    server, and gating this on the token would report every one of them as disconnected.
    """
    return EndpointStatusOut(
        connected=bool(stored.get('base_url')),
        host=_host_of(stored.get('base_url', '')),
        models=[str(m) for m in stored.get('models') or []],
        # The annotation the save already put in the blob. Absent is the shape a connection
        # stored before this existed has, and it reads as the same answer an unclassifying
        # server gives — "nothing was said", i.e. every model selectable.
        embedding_models=[str(m) for m in stored.get('embedding_models') or []],
        # The other half of the same annotation, and the only one that can stop a turn:
        # `no-tools` is a server that answers a tool call in prose, so a step that offered
        # tools would read nothing and say it worked. Absent is 'we could not ask'.
        tool_support=str(stored.get('tool_support') or ''),
        compat=dict(stored.get('compat') or {}),
        token_set=bool(stored.get('auth_token')),
        listing=team_pass.fingerprint(stored),
        checks={**dict(stored.get('checks') or {}), 'models': readiness.tested(stored)}
        if stored.get('checks')
        else {},
    )


@router.put('/projects/{project_id}/endpoint/', response=EndpointStatusOut)
def save_endpoint(request, project_id: int, data: EndpointWriteIn):
    """Store a connection, but only one a finished Test server run tested (R553).

    THE SAVE ADOPTS THE RUN instead of probing again: the run already asked everything, and
    a ten-minute re-run inside a PUT cannot fit hosted's 120 s gateway. The guard IS re-run
    here (`endpoint_checks.adopt`), and the run must match what is being saved — same
    person, same address, key, model and guard kind. 409 when there is no such run ("test
    first"), 422 with the failing checks named when a required one failed, 422 with the
    guard's sentence when the address is refused.
    """
    project = api.get_owned_project_or_404(request, project_id)
    run = endpoint_checks.adopt(
        request.user, project, data.base_url, data.token, data.model, data.check_run_id
    )
    credential, _ = ProjectCredential.objects.get_or_create(project=project)
    use_own_keys(project)
    out = _store(credential, data, run)
    after_connect(
        request, 'endpoint', project=project, endpoint=credential.endpoint, tested=_tested(run)
    )
    return out


def _tested(run) -> str:
    return run.report.get('model') or run.tested_model or ''


def _store(credential, data: EndpointWriteIn, run) -> EndpointStatusOut:
    """Write what the adopted run concluded onto a project's or a workspace's row."""
    verdict = run.report['legacy']
    previous = credential.endpoint
    # A blank key on the SAME server leaves its key alone -- clearing is Disconnect, its own
    # gesture -- so connecting it again (a wizard, Change) never wipes the key or the other
    # models' Test results kept under it.
    token = endpoint_keep.kept_key(previous, data.base_url, endpoint_checks.clean_token(data.token))
    # The discovery half of the probe rides along, so a read — and, later, a model picker —
    # needs no round trip to the user's server.
    credential.endpoint = {
        # What the probe VALIDATED, not what was typed. `urlguard.canonical` is the one
        # normaliser (its AST gate forbids a second); storing the raw paste is how a URL
        # with a fragment tested green here and then dialled the server root at run time.
        'base_url': urlguard.canonical(data.base_url),
        'auth_token': token,
        # WHAT THE PROBE CONCLUDED, never what was typed. For a server that listed its
        # models this is the server's own answer; for one that lists nothing it is the single
        # name the user supplied, which the prober already decided is the list.
        'models': list(verdict['models']),
        # The capability half of the same probe. Dropping it would have made the cloud
        # record a different shape from the local one for no reason — and R351 forbids a
        # re-probe on read, so the only repair would have been disconnect-and-reconnect.
        'embedding_models': list(verdict['embedding_models']),
        # Whether the box can run a tooled turn at all. Dropping it here would let a cloud
        # connection record a different shape from the local one for no reason, and R351
        # forbids a re-probe on read — so the only repair would be disconnect-and-reconnect.
        'tool_support': verdict['tool_support'],
        # The compatibility record, keyed by model — what every turn's output budget is
        # derived from. ⚠ The setter below is a WHITELIST (D18): a key not named there is
        # dropped silently, which is why `compat` is named there too. One merge rule with
        # the check runs that also write it (`readiness.merged_compat`).
        'compat': readiness.merged_compat(previous, data.base_url, token, verdict['compat']),
        # What the run found, statuses only, PER MODEL (D2): this model's entry is added or
        # replaced, and the others kept while the address and key are unchanged. The
        # setter's whitelist names the key (D18).
        'checks': readiness.merged(
            previous,
            data.base_url,
            token,
            run.report.get('model') or run.tested_model,
            endpoint_checks.stored_summary(run),
        ),
    }
    credential.save(update_fields=['endpoint_enc', 'updated_at'])
    return _status_out(credential.endpoint)


@router.get('/projects/{project_id}/endpoint/', response=EndpointStatusOut)
def endpoint_status(request, project_id: int):
    return _status_out(_stored(api.get_owned_project_or_404(request, project_id)))


@router.delete('/projects/{project_id}/endpoint/', response=EndpointStatusOut)
def disconnect_endpoint(request, project_id: int):
    """Take the connection off — address, key and model list together, because a half-cleared
    connection is a project still pointed at a server with no key, or holding a key for
    nowhere. A project with no credential row has nothing to clear and says so."""
    project = api.get_owned_project_or_404(request, project_id)
    credential = getattr(project, 'credential', None)
    if credential is not None:
        credential.endpoint = {}
        credential.save(update_fields=['endpoint_enc', 'updated_at'])
    return _status_out({})


# ── The workspace's server ────────────────────────────────────────────────────
# What every project in the workspace dials when it connected none of its own, and what work
# with no project dials (`credresolve.server_for`). Any active member manages it, as with the
# workspace's keys. The prober is this process, so the kind is the profile's
# (`endpoint_checks.kind_for(None)`): the desktop backend may dial its own ports, hosted never.


def _workspace(request, workspace_id: int):
    return _workspace_member_or_403(request, workspace_id).workspace


@router.put('/workspaces/{workspace_id}/endpoint/', response=EndpointStatusOut)
def save_workspace_endpoint(request, workspace_id: int, data: EndpointWriteIn):
    """The project route's rule with no project: the save adopts a finished Test server run
    started for this person under this process's guard (`endpoint_checks.kind_for(None)`)."""
    workspace = _workspace(request, workspace_id)
    run = endpoint_checks.adopt(
        request.user, None, data.base_url, data.token, data.model, data.check_run_id, workspace
    )
    credential = WorkspaceCredential.of(workspace, create=True)
    out = _store(credential, data, run)
    after_connect(
        request, 'endpoint', workspace=workspace, endpoint=credential.endpoint, tested=_tested(run)
    )
    return out


@router.get('/workspaces/{workspace_id}/endpoint/', response=EndpointStatusOut)
def workspace_endpoint_status(request, workspace_id: int):
    row = WorkspaceCredential.of(_workspace(request, workspace_id))
    return _status_out(row.endpoint if row is not None else {})


@router.delete('/workspaces/{workspace_id}/endpoint/', response=EndpointStatusOut)
def disconnect_workspace_endpoint(request, workspace_id: int):
    row = WorkspaceCredential.of(_workspace(request, workspace_id))
    if row is not None:
        row.endpoint = {}
        row.save(update_fields=['endpoint_enc', 'updated_at'])
    return _status_out({})
