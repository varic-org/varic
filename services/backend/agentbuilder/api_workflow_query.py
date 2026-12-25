"""Smart query: a database's schema and a plain request, turned into SQL to review."""

from ninja.errors import HttpError

from devtools.connection_scope import usable

from .api_workflow_ns import aw
from .api_workflow_schemas import GenerateQueryIn, GenerateQueryOut

router = aw.router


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
    conn = usable(request.user, project).filter(id=data.connection_id).first()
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
    aw._stamp_valid(conn)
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
