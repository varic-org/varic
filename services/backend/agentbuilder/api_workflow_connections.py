"""Integration connections (host-bound creds, referenced by id) and the smart-query
builder that turns a prompt into a reviewable read-only SELECT.

Lifted verbatim out of `api_workflow.py` (2026-08-22 file-size paydown).

`router` IS api_workflow.py's router, read once at module scope through the late-bound
view — api_workflow.py binds it before it imports this module, and the decorators below
stay byte-identical because of it. Importing this module is what REGISTERS these routes;
api_workflow.py imports the route modules last, and that import order is the registration
order. Everything else api_workflow defines is read as `aw.<name>` — one address per
helper, never a by-value import, so a test that patches `agentbuilder.api_workflow.<name>`
reaches the real call site.
"""

from django.utils import timezone
from ninja.errors import HttpError

from credentials_core import (
    GRANT_EXPIRED,
    PUBLIC_CONFIG_KEYS,
    TOKEN_SCOPES,
    VALIDATED_AT,
    VALIDATION_ERROR,
    Verdict,
    acting_row_id,
    checkable,
    conflict_pair,
    kept_keys,
    kind_for,
    not_reached,
    record_state,
    row_for,
    stamps,
    survivor_public_config,
    unasked,
    validate,
)
from devtools.connection_scope import manageable_q, mode_of, visible

from . import hosted_save, slack_team
from .api_workflow_ns import aw
from .api_workflow_schemas import (
    ConnectionIn,
    ConnectionRow,
    GenerateQueryIn,
    GenerateQueryOut,
    ResolveConflictIn,
    SetEnabledIn,
)
from .mcp_oauth import guard
from .models import Connection

router = aw.router


# --- connections (the Integrations layer — host-bound creds, referenced by id) --


#: `_conn_row` computes `acts` for itself unless the caller has the group in hand. A
#: sentinel rather than `None`, because None is a legitimate answer (an empty group) and a
#: default that quietly meant "false" would make a wrong `acts` the easy mistake — and `acts`
#: is the field the UI uses to tell the user which credential is spending their money.
_UNSET = object()

#: The reserved keys that describe the SECRET rather than the ROW. The rest of
#: `PUBLIC_CONFIG_KEYS` — adoption provenance, the conflict record, `was_effective` — stays true
#: of the connection whichever token it holds, so an edit preserves it. These three are the
#: vendor's verdict on one specific string of bytes, so carrying them onto a REPLACEMENT secret
#: lies in both directions: a kept stamp lets the claim gate spend a token nobody ever checked,
#: and a kept failure keeps refusing a token that now works. Dropping them returns the row to
#: `unchecked`, which is the honest answer — a verdict is WRITTEN, by
#: `POST /connections/{conn_id}/validate/`, never assumed by an editor.
_SECRET_STAMPS = (VALIDATED_AT, VALIDATION_ERROR, TOKEN_SCOPES, GRANT_EXPIRED)


def _acting_ids(rows) -> dict:
    """`{integration: the pk that acts}` for rows already in creation order.

    Grouped here because a listing spans integrations while `acting_row_id` answers about
    one. Ordering is by `pk` and NEVER by `Connection.Meta.ordering` (`['integration',
    'name']`): that ordering exists to render a tidy list, and using it to pick an identity
    makes preference ALPHABETICAL — the bug already fixed once in `credresolve/store.py`,
    where renaming a connection silently changed which token acted.
    """
    groups = {}
    for row in rows:
        # DISABLED ROWS ARE NOT CANDIDATES. A turned-off connection is one `resolve` refuses
        # to spend, so naming it as the acting credential would have the screen grey a row out
        # and label it the one being spent in the same breath.
        if not row.enabled:
            continue
        groups.setdefault(row.integration, {})[row.pk] = row.public_config
    return {integration: acting_row_id(g) for integration, g in groups.items()}


def _conn_row(c: Connection, acting_id=_UNSET) -> dict:
    """The wire shape. `state` and `can_check` are SERVED for the same reason `acts` is.

    The surface had its own copy of the stamp-reading rule, in TypeScript, and it disagreed
    with the run gate about an unstamped row — the gate spent it, the screen warned it was
    unverified. `credentials_core.state` is now the only place that classifies a row, and
    both planes hand the answer to the UI instead of each deriving one.

    `can_check` is the honest answer to "will Check now work". It is FALSE for ~20 of the 23
    catalog integrations, whose credentials this plane has no vendor check for at all, and
    offering them a button that can only 400 is a lie one HTTP status further along. It is a
    property of (integration, plane) — never of the row — so a stamped Slack connection is
    `valid` AND unable to be re-asked, which is exactly true.
    """
    if acting_id is _UNSET:
        rows = _same_scope(c).filter(integration=c.integration)
        acting_id = _acting_ids(rows.order_by('pk')).get(c.integration)
    # `project.execution_mode` and not `CLOUD`: a project that RUNS on someone's Mac keeps
    # its records here, and its Anthropic credential is the subscription — the same
    # expression `validate_connection` refuses on, so the two cannot drift apart. A
    # workspace's row is dialled wherever this backend runs (`mode_of`).
    can_check = checkable(c.integration, mode_of(c.project))
    return {
        'id': c.id,
        'integration': c.integration,
        'name': c.name,
        'public_config': c.public_config,
        'secret_keys': sorted(c.secret_config.keys()),
        'acts': c.pk == acting_id,
        'state': record_state(c.public_config, can_check=can_check),
        'can_check': can_check,
        'unreached': not_reached(c.public_config),
        # SERVED, never held in tab state: Release 2 needs turning a connection off to have a
        # visible effect at the node, and a flag the screen keeps to itself cannot have one.
        'enabled': c.enabled,
    }


def _same_scope(c: Connection):
    """The rows that compete with `c` for `acts`: its project's own, or its workspace's."""
    keys = ('project_id', 'workspace_id', 'cloud_workspace_id')
    return Connection.objects.filter(**{key: getattr(c, key) for key in keys})


def _owned_connection(request, conn_id: int) -> Connection:
    """The row, or 404, for a person who may change it (`connection_scope.manageable_q`): any
    active member for a workspace's row, the owner for a project's own."""
    found = Connection.objects.filter(manageable_q(request.user), id=conn_id).first()
    if found is None:
        raise HttpError(404, 'Connection not found')
    return found


def _scope(request, project_id, workspace_id):
    """`(project, workspace)` a listing or a create is for: a project (with its workspace), or
    the workspace named, else the active one."""
    if project_id is not None:
        project = aw._get_project(request, project_id)
        return project, project.workspace
    from devtools.api.projects import _active_workspace_or_403

    return None, _active_workspace_or_403(request, workspace_id)


@router.get('/connections/', response=list[ConnectionRow])
def list_connections(
    request,
    project_id: int | None = None,
    workspace_id: int | None = None,
    integration: str | None = None,
):
    """A project's connections -- its workspace's and any of its own -- or the workspace's."""
    project, workspace = _scope(request, project_id, workspace_id)
    # `select_related`: `_conn_row` reads `project.execution_mode` for `can_check`, and
    # without it that is one query per row.
    qs = visible(project, workspace).select_related('project')
    if integration:
        qs = qs.filter(integration=integration)
    rows = list(qs)
    # The listing keeps `Meta.ordering` — it is a tidy list and that is all it is. `acts` is
    # computed off a pk-ordered copy, which is the ONLY order preference may be read from. A
    # project's own AI account acts ahead of the workspace's only where the resolver reads it
    # (`credresolve.spends_own`: not when the project spends its workspace's AI).
    from devtools.credresolve.facade import spends_own

    ordered = sorted(rows, key=lambda c: c.pk)
    acting = aw._acting_ids([c for c in ordered if c.project_id is None])
    if spends_own(project):
        acting.update(aw._acting_ids([c for c in ordered if c.project_id is not None]))
    return [aw._conn_row(c, acting.get(c.integration)) for c in rows]


@router.post('/connections/', response=ConnectionRow)
def create_connection(request, data: ConnectionIn):
    """Connected once, for the whole workspace: every project in it and its project-less agents
    and chats use it. Any active member may. GitHub and Slack are held ONCE per workspace
    (R617): saving one where the workspace already has it saves onto that row."""
    workspace = guard.workspace_for(request, data)
    if data.integration in ONE_PER_WORKSPACE:
        held = visible(None, workspace).filter(integration=data.integration).first()
        if held is not None:
            return _save(request, held, data)
    guard.refuse_sign_in(data)
    _refuse_team_id(None, data)
    note = guard.refuse_address(data.public_config)
    c = Connection(
        owner=request.user,
        workspace=workspace,
        integration=data.integration,
        name=data.name,
        public_config=guard.form_public(data.public_config),
    )
    c.secret_config = {k: v for k, v in (data.secrets or {}).items() if v}
    slack_team.bind(c, workspace)
    hosted_save.checked(c)
    c.save()
    _github_changed(c)
    return {**aw._conn_row(c), 'note': note}


#: The integrations a workspace holds once (R617; enforced by a constraint on `Connection`).
ONE_PER_WORKSPACE = ('github', 'slack')


def _refuse_team_id(c, data) -> None:
    """Only connecting Slack (OAuth, the desktop paste) binds a team: a client-named
    `team_id` would claim another tenant's team, or squat one before its owner connects it."""
    if (data.integration if c is None else c.integration) != 'slack':
        return
    sent = (data.public_config or {}).get('team_id')
    stored = ((c.public_config or {}) if c is not None else {}).get('team_id')
    if sent is not None and sent != stored:
        raise HttpError(422, 'A Slack team is set by connecting Slack, not by editing it.')


@router.put('/connections/{conn_id}/', response=ConnectionRow)
def update_connection(request, conn_id: int, data: ConnectionIn):
    return _save(request, aw._owned_connection(request, conn_id), data)


def _save(request, c, data):
    """An edit of `c`. A replaced GitHub token is a different identity: the row takes the
    member who saved it as its owner (commits are authored as `row.owner`)."""
    guard.refuse_sign_in(data)
    _refuse_team_id(c, data)
    c.name = data.name
    # MERGED, never replaced: `public_config` carries provenance, the conflict record,
    # `was_effective` and the stamps the claim gate reads, none of which the editor sends.
    # TWO reserved groups (`credentials_core.provenance`): a STAMP wins over the form; an
    # ADDRESS and `kept_keys` (Slack's `approvers`, `channels`, `team_id`) only fill in what
    # the form left out — an untouched approvers box must not widen who may approve a paid run.
    stored_public = c.public_config or {}
    reserved = {k: v for k, v in stored_public.items() if k in PUBLIC_CONFIG_KEYS}
    kept = {k: v for k, v in stored_public.items() if k in kept_keys(c.integration)}
    c.public_config = {**kept, **guard.form_public(data.public_config), **reserved}
    signed = guard.signed_in(stored_public)
    note = ''
    if moved := stored_public.get('url') != c.public_config.get('url'):
        note = guard.refuse_address(c.public_config)
        if not signed and c.secret_config and not any((data.secrets or {}).values()):
            raise HttpError(422, 'A new address does not take the saved secrets: enter them again.')
    stored = {} if moved else c.secret_config  # a blank secret keeps the stored one
    merged, replaced = dict(stored), moved
    for k, v in (data.secrets or {}).items():
        if v:
            merged[k] = v
            replaced = replaced or stored.get(k) != v
    if replaced:
        # Popped from the MERGED dict: a caller handing the stored `public_config` back would
        # otherwise re-supply the stale stamp itself.
        for key in _SECRET_STAMPS:
            c.public_config.pop(key, None)
        if c.integration == 'github':
            c.owner = request.user
    c.secret_config = merged
    if moved and signed:
        guard.unsign_moved(c, timezone.now().isoformat())
    slack_team.bind(c, c.workspace, stored.get('bot_token', ''))
    hosted_save.checked(c)
    c.save(update_fields=['name', 'public_config', 'secret_config_enc', 'owner'])
    if replaced:
        _github_changed(c)
    return {**aw._conn_row(c), 'note': note}


def _github_changed(c) -> None:
    """The workspace's GitHub changed: a box copy that failed on it tries again."""
    if c.integration == 'github' and c.project_id is None:
        from .api_workflow_github_repos import retry_copies

        retry_copies(c.workspace)


@router.delete('/connections/{conn_id}/', response={200: None})
def delete_connection(request, conn_id: int):
    found = Connection.objects.filter(manageable_q(request.user), id=conn_id).first()
    if found is None:
        raise HttpError(404, 'Connection not found')
    from .mcp_oauth.flow import sign_out

    sign_out(found)  # a signed-in row signs out at the vendor before it goes
    found.delete()
    return 200, None


@router.post('/connections/{conn_id}/enabled/', response=ConnectionRow)
def set_connection_enabled(request, conn_id: int, data: SetEnabledIn):
    """Turn a connection off, or back on. ITS OWN ROUTE, and that is the design.

    A field on `PUT /connections/{id}/` would have been fewer lines and is wrong twice:
    `PUT` is a form save that carries the vendor config, so a toggle would have to resend a
    host and a port it does not have, and a save that omitted the field would default it back
    to True — a user's turn-off silently undone by editing the name.

    ONLY `enabled` is written (`update_fields`), so a toggle cannot touch the secret, the
    stamps, the conflict record or the address. Turning off keeps every one of them; that is
    the whole difference between this and `DELETE`, which destroys the secret.
    """
    connection = _writable_connection(request, conn_id)
    connection.enabled = data.enabled
    connection.save(update_fields=['enabled'])
    return aw._conn_row(connection)


# --- the two things a credential surface has to be able to DO (R293) ---------


def _writable_connection(request, conn_id: int) -> Connection:
    """The row, or 404 — for a person who may change it (`_owned_connection`).

    Same guard `update_connection` applies, and 404 rather than 403 for the same reason
    `get_owned_project_or_404` does: a 403 tells a prober that the id exists and belongs to
    someone else, which is a tenant enumeration wearing a permission check's clothes.
    """
    return aw._owned_connection(request, conn_id)


@router.post('/connections/{conn_id}/validate/', response=ConnectionRow)
def validate_connection(request, conn_id: int):
    """Ask the vendor about THIS row's secret and stamp the answer on THIS row.

    Two things need this and neither is served by `POST /credentials/revalidate/`, which
    validates whatever the resolver picked:

    **R293 needs both records of a conflict validated INDEPENDENTLY**, so the card can say
    which token GitHub actually accepts. Validating only the winner answers the question the
    user is not asking — they already know the winner works, or they would not be choosing.

    **This is the writer that drains `unchecked`.** `_validation_state` reads an UNSTAMPED
    connection as valid, deliberately, because no connection writer validated anything and
    reading silence as failure would refuse every claim for exactly the projects this phase
    creates. That asymmetry is a debt with this endpoint as its repayment: once a row can be
    stamped, a missing stamp stops being evidence of nothing.
    """
    connection = _writable_connection(request, conn_id)
    kind = kind_for(connection.integration, mode_of(connection.project))
    spec = row_for(connection.integration, kind) if kind else None
    if spec is None:
        raise HttpError(400, f'{connection.integration} connections hold no credential to check.')
    secret = (connection.secret_config or {}).get(spec.secret_key)
    verdict = _probe(connection, kind, secret)
    if verdict is None:
        # A kind with no vendor check FROM HERE — a Claude subscription, which is checked by
        # driving the CLI on the machine that runs it, wherever its bytes are kept. Refusing
        # is the honest answer: stamping `validated_at: None` would record a rejection the
        # vendor never made, and `_validation_state` reads that back as a failure that
        # refuses runs.
        raise HttpError(400, f'{spec.label} cannot be checked from here.')
    if verdict.unreached:
        # Nothing was said about the credential, so no refusal is recorded: the row reads
        # as not checked. The same answer the project's own door gives (`_stamp`).
        connection.public_config = unasked(connection.public_config)
    else:
        connection.public_config = {
            **(connection.public_config or {}),
            **stamps(verdict, timezone.now().isoformat()),
        }
    connection.save(update_fields=['public_config'])
    # Said on THIS answer only: the row keeps no trace of a check that reached nobody.
    return {**aw._conn_row(connection), 'unreached': bool(verdict.unreached)}


def _probe(connection, kind, secret):
    """The vendor's answer for this row's secret: on the project's repo, or -- a workspace's
    GitHub -- on its projects' repos (`devtools.github_probe`)."""
    from devtools import github_probe

    if connection.project is not None or connection.integration != 'github':
        repo = connection.project.github_repo if connection.project is not None else ''
        return validate(kind, secret, github_repo=repo)
    default_repo = str((connection.public_config or {}).get('repo') or '')
    return github_probe.probe(connection.workspace_id, kind, secret, default_repo)


def _stamp_valid(connection: Connection) -> None:
    """Record a DECIDED-VALID verdict a path outside `validate_connection` already earned.

    Its callers are paths where a vendor has just served a real request on this row's own
    secret. `stamps()` and never a hand-written key — a stamp under a name the readers do not
    check is a credential that silently reads as never-validated — and only the success side
    is ever recorded here: a failure on these paths is ambiguous, and a rejection nobody made
    refuses runs.
    """
    connection.public_config = {
        **(connection.public_config or {}),
        **stamps(Verdict(True, None, ''), timezone.now().isoformat()),
    }
    connection.save(update_fields=['public_config'])


@router.post('/connections/{conn_id}/resolve-conflict/', response=ConnectionRow)
def resolve_connection_conflict(request, conn_id: int, data: ResolveConflictIn):
    """The user answers R293: keep this credential, delete the other one.

    ORDER IS LOAD-BEARING. `was_effective` — R293's *"the record of what was effective before
    the change survives on the connection"* — is written on the row adoption CREATED, which
    on a resolution the user decides against is the row about to be deleted. It is carried
    onto the survivor first (`survivor_public_config`), because deleting is the one moment it
    can be lost and nothing afterwards can reconstruct it.

    There is deliberately no "dismiss": R293 says a dismissed conflict is the invisible-loser
    state the whole change exists to remove. Both outcomes here delete a row.
    """
    connection = _writable_connection(request, conn_id)
    rows = {
        row.pk: row for row in _same_scope(connection).filter(integration=connection.integration)
    }
    pair = conflict_pair({pk: row.public_config for pk, row in rows.items()}, connection.pk)
    if pair is None:
        raise HttpError(404, 'No conflict to resolve on this connection.')
    if data.winner_id not in pair:
        # 404, not 400: an id that is not part of THIS conflict may still be a row in another
        # tenant, and a distinguishable refusal is how a prober learns which.
        raise HttpError(404, 'Connection not found')
    loser = rows[next(pk for pk in pair if pk != data.winner_id)]
    survivor = rows[data.winner_id]
    survivor.public_config = survivor_public_config(survivor.public_config, loser.public_config)
    survivor.save(update_fields=['public_config'])
    loser.delete()
    return aw._conn_row(survivor)


@router.post('/generate-query/', response=GenerateQueryOut)
def generate_query(request, data: GenerateQueryIn):
    """Smart query: introspect the chosen database's schema and turn the user's
    natural-language request into a reviewable read-only SELECT. Build-time only —
    the user reviews/edits the SQL before it's frozen into the node."""
    from devtools.local_box import on_this_computer
    from llm_core.providers.vendor_complete import VendorRefused

    from .integrations.db_live import LiveDatabaseBackend
    from .model_access import for_call
    from .nl_query import generate_sql, introspect_schema, is_safe_select

    project = aw._get_project(request, data.project_id)
    conn = visible(project).filter(id=data.connection_id).first()
    if conn is None:
        raise HttpError(404, 'Connection not found')
    if conn.integration != 'database':
        raise HttpError(400, 'Smart query needs a database connection.')
    if not (data.prompt or '').strip():
        raise HttpError(400, 'Describe what to fetch first.')

    try:
        call, model = for_call(project, '', 'extract')
    except VendorRefused as exc:
        raise HttpError(400, str(exc)) from None

    backend = LiveDatabaseBackend(
        conn.public_config, conn.secret_config, private_ok=on_this_computer()
    )
    try:
        schema = introspect_schema(backend)
    except Exception as exc:  # connection/SQL error — surface, don't 500
        # NOT a rejection, so nothing is stamped. A schema read fails for reasons that have
        # nothing to do with the credential — an unreachable host, a permissions quirk, a
        # driver — and `validated_at: None` here would record a refusal the database never
        # made, which every reader treats as a real failure.
        raise HttpError(502, f'Could not read the database schema: {str(exc)[:160]}')
    # THE VENDOR ANSWERED. A database that served an introspection accepted these
    # credentials, which is the same class of evidence Slack's OAuth exchange gives — and a
    # `database` connection has no vendor check of its own (`checkable` is False for it), so
    # without this it can never leave `stored`. Recording a success we already have costs a
    # write; discarding it is how `unchecked` became absorbing in the first place.
    _stamp_valid(conn)
    if not schema:
        raise HttpError(422, 'No tables found in this database (public schema).')

    try:
        sql = generate_sql(call, model, data.prompt, schema)
    except VendorRefused as exc:
        raise HttpError(400, str(exc)) from None
    except Exception as exc:
        raise HttpError(502, f'Could not generate the query: {str(exc)[:160]}')

    warning = (
        None
        if is_safe_select(sql)
        else ('This is not a plain read-only SELECT — review it carefully before running.')
    )
    return GenerateQueryOut(sql=sql, warning=warning)
