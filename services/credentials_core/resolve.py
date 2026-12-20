"""One precedence order, for both secrets, on both planes.

It replaces four chains that today produce THREE different winners for the same two tables:
the builder prefers the connection, the webhook path never looks at one, the cloud runner
cannot see one at all, and anthropic prefers the settings credential. A project with a good
token in Integrations and a stale one in Settings therefore has working workflows and broken
coding runs. That is not a bug in any one of those chains; it is what having four of them
means.

The order, top to bottom:

  1. the connection a step named explicitly  — the graph asked for THIS identity
  2. the project's own connection
  3. None

NONE MEANS REFUSE. There is deliberately no fallback between rungs, in either direction: if
the user selects this and it cannot work, it fails. A refusal is recoverable; a silent identity
swap is not. Acting as Varic instead of the project is not a rung here: it is another token
altogether (`devtools.varic_github`), and its caller says who acted.

Pure by construction: no I/O of its own, no clock, no framework. It calls only the store it
was handed, which is what makes every rung below testable against a dict.
"""

from .registry import kind_for, row_for
from .spec import Resolved


def resolve(
    store,
    project_ref,
    integration,
    execution_mode,
    *,
    connection_id=None,
    model_access=None,
):
    """The acting credential for this project, or None to refuse.

    `connection_id` is keyword-only because it belongs to the REQUEST (a step named a
    connection). A caller that names none gets the project's own.

    `model_access` is `registry.kind_for`'s: a host that stores the project's choice passes
    it, and one that does not gets the plane's kind as before.
    """
    kind = kind_for(integration, execution_mode, model_access)
    if kind is None:
        return None

    # A TURNED-OFF CONNECTION IS NEVER SPENT, and this is the line that makes that true.
    # It is deliberately above every rung, so an explicitly named disabled connection refuses
    # too: a step that names a row the user has switched off must fail loudly rather than
    # quietly fall through to a different credential. Removing this line breaks nothing
    # visibly — the UI would still hide the row — which is exactly why the promise has to be
    # kept here and is tested here (`test_resolve`), not at the button.
    views = [v for v in store.connections(project_ref, integration) if v.enabled]

    if connection_id is not None:
        return _held(store, _named(views, connection_id), integration, kind)
    return _held(store, views[0] if views else None, integration, kind)


def _named(views, connection_id):
    """The view for an explicitly requested row. A row-less identity cannot satisfy an
    explicit id, because there is no id to have named it.
    String-compared because one plane keys on int and the other on text, and neither may be
    able to impersonate the other by coercion."""
    wanted = str(connection_id)
    for view in views:
        if view.id is not None and str(view.id) == wanted:
            return view
    return None


def _held(store, view, integration, kind):
    """Ask the store for the secret behind one view, or refuse.

    A view whose store has no source for `kind` returns None here rather than raising — the
    hosted backend's store serves no subscription token (`MODEL_ACCESS_SUBSCRIPTION_STORE`
    is off there), and that is an absent capability. An empty
    string is the same answer as no answer: a blank secret authenticates nothing, and letting
    one through only moves the failure to a vendor 401 with no idea which identity produced it.
    """
    if view is None:
        return None
    value = store.secret(view, kind)
    if not value:
        return None
    row = row_for(integration, kind)
    return Resolved(
        value=value,
        integration=integration,
        kind=kind,
        source_label=view.name or (row.label if row else kind),
        connection_id=view.id,
    )
