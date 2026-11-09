"""One precedence order, for both secrets, on both planes.

It replaces four chains that today produce THREE different winners for the same two tables:
the builder prefers the connection, the webhook path never looks at one, the cloud runner
cannot see one at all, and anthropic prefers the settings credential. A project with a good
token in Integrations and a stale one in Settings therefore has working workflows and broken
coding runs. That is not a bug in any one of those chains; it is what having four of them
means.

The order, top to bottom:

  1. the connection a step named explicitly  — the graph asked for THIS identity
  2. the shared identity, when the project chose one AND the caller is allowed to use one
  3. the project's own connection
  4. None

WHO MAY REACH RUNG 2 IS A PROPERTY OF THE CALLER, NOT OF THE PROJECT. `review_identity` used
to be the whole gate, and `review_identity` is a plain owner-settable field next to a
free-text repo name. So every consumer of this module — the runner credential endpoint, repo
clones, branch listings, ticket file sets, rulebook scans, the cage, extension builds — could
reach the platform's shared varic-bot PAT by setting one enum, and the runner endpoint
serialized it off the box to whoever held that project's runner token. The field's own
docstring scopes it to posting reviews; nothing made that true.

`purpose` is what makes it true. The shared rung is a review byline, so only a review-posting
caller can select it, and the DEFAULT IS THE SAFE ONE: a caller that says nothing gets the
project's own credential or a refusal, and can never be talked into the shared secret by a
value the tenant controls. A gate you have to remember to ask for is the defect; a gate that
is on until you name a reason is the fix.

Falling to rung 3 for a bot project on a non-review call is not the fallback R92 forbids.
R92 is about a review PUBLISHED under a name nobody chose; there is no byline on a clone, and
the project's own credential is by definition the project's own. Rung 2 still refuses rather
than crossing over: a review-posting caller on a project that chose the bot gets the bot or
gets None, never the human.

NONE MEANS REFUSE. There is deliberately no fallback between rungs, in either direction: if
the user selects this and it cannot work, it fails. Both fallbacks that used to live in
`github_identity.py`
posted as somebody the user had not chosen, and a review carries a public name: the wrong one
is already published by the time anyone notices. A refusal is recoverable; a silent identity
swap is not.

Pure by construction: no I/O of its own, no clock, no framework. It calls only the store it
was handed, which is what makes every rung below testable against a dict.
"""

from .registry import SHARED_IDENTITY_INTEGRATIONS, kind_for, row_for
from .spec import Resolved

#: `Project.review_identity` values. Not integration ids — these name WHOSE identity acts,
#: and both planes already persist this exact field.
ACCOUNT = 'account'
BOT = 'bot'

#: What the caller will DO with the credential. Two values, because there are exactly two
#: answers that matter: one that may spend a secret shared across tenants, and everything
#: else. `OWN_ONLY` is the default everywhere, including in both facades, so reaching the
#: shared rung takes a deliberate word at the call site.
OWN_ONLY = 'own-only'
POST_REVIEW = 'post-review'


def resolve(
    store,
    project_ref,
    integration,
    execution_mode,
    *,
    connection_id=None,
    review_identity=ACCOUNT,
    purpose=OWN_ONLY,
    model_access=None,
):
    """The acting credential for this project, or None to refuse.

    `connection_id`, `review_identity` and `purpose` are keyword-only because they are
    properties of the REQUEST (a step named a connection; the project picked an identity; the
    caller says what it is for), while the first four arguments identify the project and what
    it needs. A caller that names none of them gets rung 3, which is the common case and the
    safe one.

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
    shared = _shared_acts(integration, review_identity, purpose)
    return _held(store, _first(views, shared=shared), integration, kind)


def _shared_acts(integration, review_identity, purpose):
    """Whether the SHARED identity is the one that acts. Three conditions, all required.

    The integration test is not decoration and it is the second defect this predicate closes:
    `review_identity` is a GitHub setting, but the old code read it before it looked at rows,
    for every integration. No plane offers a shared Anthropic view, so a project that chose
    varic-bot for its reviews resolved a NULL Anthropic credential on every model step while
    its Claude subscription sat present in the keychain — one enum on the GitHub screen,
    silently disabling the model.
    """
    return (
        integration in SHARED_IDENTITY_INTEGRATIONS
        and review_identity == BOT
        and purpose == POST_REVIEW
    )


def _named(views, connection_id):
    """The view for an explicitly requested row. A row-less identity — shared, or a legacy
    secret — cannot satisfy an explicit id, because there is no id to have named it.
    String-compared because one plane keys on int and the other on text, and neither may be
    able to impersonate the other by coercion."""
    wanted = str(connection_id)
    for view in views:
        if view.id is not None and str(view.id) == wanted:
            return view
    return None


def _first(views, *, shared):
    """Reads the flag, never `id is None`: a legacy secret has no row either, and treating
    it as the shared bot would post under a name nobody picked."""
    for view in views:
        if view.shared == shared:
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
