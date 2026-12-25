"""The request/response shapes the workflow API declares INLINE.

Lifted verbatim out of `api_workflow.py` (2026-08-22 file-size paydown) into a
LEAF that imports nothing from this package, so the route modules sharing it
cannot cycle. These are the one part of the family NOT read through the
`aw` view: a Schema is named in a DECORATOR (`response=list[SkillRow]`) and in
parameter ANNOTATIONS, both evaluated at import time, so a view-routed read would
edit a decorator and ask a half-built parent for a class it has not bound yet.

The already-shared shapes still live in `schemas.py`; only the inline ones moved.
"""

from ninja import Schema
from pydantic import StrictInt


class GateDecision(Schema):
    """Which of a paused gate's proposals to execute; the rest are rejected.

    `verdict` is PR-review-only: it sets the GitHub review type
    (comment | approve | changes). Omit to auto-pick (critical → request changes,
    else comment). Ignored by non-review gates."""

    approved_indices: list[int] = []
    verdict: str | None = None


class RunDefinitionIn(Schema):
    """Optional run parameters: merged into the trigger payload (e.g. the PR number
    a manual comment-fix run targets). Shape is workflow-specific — validated by the
    node that consumes it, not here."""

    trigger_payload: dict = {}


class SkillIn(Schema):
    #: The workspace it belongs to: named, through one of its projects, else the active one.
    workspace_id: int | None = None
    project_id: int | None = None
    name: str
    description: str = ''
    body: str = ''
    # OPTIONAL, and None means LEAVE IT ALONE (R167) — mirror of the local SkillIn. A
    # client that predates the field (an older desktop build, the orchestrator proxy)
    # must be safe by default: defaulting to `[]` here would make a plain rename wipe
    # the shape that decides whether the step reviews anything at all.
    returns: list | None = None


class SkillRow(Schema):
    id: int
    name: str
    description: str
    body: str
    returns: list = []


class ConnectionIn(Schema):
    #: Where a NEW connection lands: the workspace named, else the project's, else the active
    #: one. Always the workspace's own row (`project` NULL) -- integrations connect once.
    project_id: int | None = None
    workspace_id: int | None = None
    integration: str
    name: str
    public_config: dict = {}
    secrets: dict = {}  # only non-empty values are written; blanks keep existing


class ConnectionRow(Schema):
    id: int
    integration: str
    name: str
    public_config: dict
    secret_keys: list[str]  # which secret fields are set — never the values
    # WHICH row the resolver would spend, among this project's rows for this integration.
    # Served rather than derivable, because the surface that has to NAME the acting
    # credential had reimplemented `credentials_core.preference_key` in TypeScript to work
    # it out — a second precedence in a second language, which is the defect this whole
    # phase exists to delete. False for every other row. It answers "which ROW acts", which is
    # the question a list of rows can act on; "which identity
    # acted" stays `Resolved.source_label`.
    acts: bool = False
    # WHAT THIS ROW'S STAMPS MEAN, classified by `credentials_core.state` — 'valid',
    # 'invalid', 'unchecked' or 'stored'. Served for the same reason `acts` is: the screen
    # had its own copy of the rule and it disagreed with the run gate about the most common
    # row in the product (an unstamped one — the gate spent it, the screen called it
    # unverified). One classifier, both readers.
    state: str = ''
    # Whether `POST /connections/{id}/validate/` can produce a verdict for this row at all.
    # False for ~20 of the 23 catalog integrations and for the local Claude subscription, so
    # the surface stops offering a "Check now" that can only 400. A property of
    # (integration, plane), never of the row: a Slack connection the OAuth callback vouched
    # for is `valid` and still cannot be re-asked from here.
    can_check: bool = False
    # A check that never got an answer, not a refusal. True on the answer to the
    # `validate/` call that could not reach the vendor (the row is left not checked), and
    # for a row stamped `invalid` by one before that was the rule (`not_reached`).
    unreached: bool = False
    # WHETHER A RUN MAY SPEND THIS ROW. A second axis, not another `state`: a turned-off
    # connection is still valid, so folding it into the vocabulary would make turning it on
    # mean "turn it on and find out". Served rather than kept in tab state, because Release 2
    # needs turning one off to have a visible effect at the node.
    #
    # It is deliberately ABSENT from `ConnectionIn`. `PUT` is a form save, and a form that did
    # not send the field would default it back to True and silently re-enable a connection the
    # user turned off; `POST /connections/{id}/enabled/` is the only writer, which also keeps a
    # toggle from replacing `public_config` on its way past.
    enabled: bool = True
    # On the answer to a save that took a new address only: the server accepted plain http to
    # an allowed private host (R797 item 5), shown under the field. '' otherwise.
    note: str = ''
    # Who may use it ('everyone' or 'restricted'), and what THIS reader may do with it. A row
    # they may not use is listed by name, kind and state, with no other detail.
    kind: str = ''  # 'source' | 'database' | '' for an account Varic reads for itself
    access: str = 'everyone'
    can_use: bool = True
    can_manage_access: bool = False
    #: Limited, and given to an agent too; false on a row this reader may not use.
    has_agents: bool = False


class ConnectionMember(Schema):
    """Someone a restricted connection is given to. `status`: their membership's, so one
    suspended since still shows."""

    kind: str = 'member'
    user_id: int
    username: str
    email: str
    status: str


class ConnectionAdmin(Schema):
    user_id: int
    username: str
    email: str
    role: str


class ConnectionAgent(Schema):
    agent_id: int
    name: str
    project_id: int | None = None
    project_deleted: bool = False


class ConnectionAccessOut(Schema):
    access: str
    can_use: bool
    can_manage_access: bool
    #: For someone who decides: why it cannot be restricted now, else null.
    refusal: str | None = None
    #: The members it is given to; empty for a reader who may not manage its access.
    members: list[ConnectionMember] = []
    #: The owners and admins, who use it without a grant; empty for the same reader.
    always: list[ConnectionAdmin] = []
    #: The agents it is given to, for everyone who talks to them; empty for the same reader.
    agents: list[ConnectionAgent] = []


class ConnectionAccessIn(Schema):
    access: str
    #: The whole set it is given to, as user ids; left out, the set stays as it is.
    user_ids: list[StrictInt] = None
    #: The whole set of agents it is given to; left out, that set stays as it is.
    agent_ids: list[StrictInt] = None


class SetEnabledIn(Schema):
    """The toggle's whole body. One field, its own route.

    A field on `ConnectionIn` would have been fewer lines and is the wrong shape twice over:
    `PUT` replaces the vendor config, so a toggle would have to resend a host and a port it
    does not know, and a form save that omitted the field would turn the connection back on.
    """

    enabled: bool


class SignInStartIn(Schema):
    """Connect with sign-in: an existing row (`conn_id`, Reconnect), a preset (`preset_id`),
    or an address someone typed (`url`, with `name`)."""

    project_id: int | None = None
    workspace_id: int | None = None
    conn_id: int | None = None
    preset_id: str = ''
    url: str = ''
    name: str = ''
    #: The page that pressed Connect is the desktop app: the browser that comes back is the
    #: system one, which has no session here and lands on a page outside every gate.
    desktop: bool = False


class SignInStartOut(Schema):
    conn_id: int
    #: `''` when the vendor could not be asked; `error_code` says why.
    authorize_url: str
    error_code: str = ''


class SignInStatusOut(Schema):
    state: str  # waiting | connected | needs_sign_in | expired | error
    reason: str = ''  # expired: 'expired' | 'left'; needs_sign_in: '' | 'moved'
    connected_by_name: str = ''
    connected_by_you: bool = False
    connected_at: str | None = None
    error_code: str = ''  # access_denied | refused_address | other


class SignInProbeIn(Schema):
    url: str


class ReachIn(Schema):
    url: str


class ReachOut(Schema):
    reached: bool
    tools: int = 0  # how many tools the server listed
    reason: str = ''  # why it was not reached, in the guard's or the session's own words


class ResolveConflictIn(Schema):
    """R293's answer: which of two conflicting credentials the user keeps.

    Only the winner is named. The loser is derived from the conflict record on the row —
    asking the caller for both ids would let a UI that misread the record delete a row that
    was never part of the conflict.
    """

    winner_id: int


class GenerateQueryIn(Schema):
    project_id: int
    connection_id: int
    prompt: str


class GenerateQueryOut(Schema):
    sql: str
    warning: str | None = None
