"""The request/response shapes the workflow API declares INLINE.

Lifted verbatim out of `api_workflow.py` (2026-08-22 file-size paydown) into a
LEAF that imports nothing from this package, so the route modules sharing it
cannot cycle. These are the one part of the family NOT read through the
`aw` view: a Schema is named in a DECORATOR (`response=list[TemplateRow]`) and in
parameter ANNOTATIONS, both evaluated at import time, so a view-routed read would
edit a decorator and ask a half-built parent for a class it has not bound yet.

The already-shared shapes still live in `schemas.py`; only the inline ones moved.
"""

from ninja import Schema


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


class TemplateRow(Schema):
    """A pre-wired seed graph the builder lands on (never a blank canvas)."""

    key: str
    name: str
    description: str
    nodes: list[dict]
    edges: list[dict]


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
    # the question a list of rows can act on — a project posting as varic-bot spends an
    # identity that has no row at all, and "which identity acted" stays `Resolved.source_label`.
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


class GitHubRepoRow(Schema):
    """One row of the repo picker — and deliberately nothing else.

    A GitHub repository object has ~90 fields. The picker renders a name and a lock; every
    extra field would be a vendor detail this product then owes forever, on a wire the
    desktop plane has to mirror.

    `description` WAS here and is gone: a repo dropdown shows no description, because the
    name is enough. A repo is chosen by name, and a second line of vendor prose under every
    row
    is the thing a list of a hundred repos is scanned past, not with.
    """

    full_name: str
    private: bool


class GitHubReposOut(Schema):
    """The picker's whole answer: WHO is connected, WHY the list looks like this, the list.

    `status` is not decoration. An empty `repos` means four different things — no account,
    an org install waiting on an admin, a revoked grant, and "you genuinely granted no
    repositories" — and a bare `[]` renders the last one for all four. The surface needs
    the reason to say anything true, so the reason is served rather than guessed.

    WHAT IS DELIBERATELY NOT HERE: the organisation a `pending` grant waits on. GitHub's
    `setup_action=request` redirect carries `setup_action` and the `state` we minted and
    nothing else — no account, no login, not even a request id (github/orgs/community
    discussion 134189) — and the installation whose account could be read is precisely the
    thing that does not exist until an admin approves. Naming the org would take an App-JWT
    call about a record GitHub has not created, so the pending sentence stays generic
    instead of being invented.
    """

    #: 'unset' (this SURFACE has no grant — this project was given none, or the wizard has
    #: not connected yet; never "the user owns none") | 'pending' | 'connected' | 'revoked'
    #: | 'incomplete'.
    #: The middle three are the account's own stored status, served verbatim so this
    #: endpoint cannot invent a vocabulary the Integrations row does not use.
    status: str
    #: The connected account's `login`, so the row can read `GitHub · @you` instead of a
    #: generic sentence. THE STORED VALUE, never derived from `repos`: an installation can
    #: sit on an organisation, so the first repository's owner is a different identity from
    #: the one whose token this is. '' when no account exists, or when the callback's
    #: `/user` lookup failed (a grant we keep rather than throw away).
    account_login: str = ''
    #: How many of this user's projects hold a COPY of this grant's token — i.e. exactly what
    #: `POST /github/disconnect/` would revoke. Served because the surface cannot know it: a
    #: browser sees the project it is looking at and nothing about the others, so a
    #: client-side count could only ever say 0 or 1 while the real answer is what makes
    #: Disconnect worth confirming.
    linked_projects: int = 0
    repos: list[GitHubRepoRow] = []


class GitHubLinkIn(Schema):
    """Point a project at one of the repositories its workspace's GitHub grants. The grant is
    the workspace's (R617); `connect_id` is accepted from older clients and ignored."""

    project_id: int
    full_name: str
    connect_id: str = ''


class GitHubUseGrantIn(Schema):
    """Make the grant a consent screen just produced (`connect_id`) the workspace's GitHub:
    the workspace of `project_id`, else `workspace_id`, else the active one."""

    connect_id: str
    project_id: int | None = None
    workspace_id: int | None = None


class GitHubDisconnectIn(Schema):
    """Which grant to destroy. The route used to take no body at all, because a person had
    exactly one GitHub identity; now they may have several, and an untargeted disconnect
    would revoke a work account because somebody removed a personal one.

    Both fields optional, and naming NEITHER removes nothing — the route stays idempotent
    rather than growing a 400 for a surface that offered a delete over a grant it could not
    read."""

    project_id: int | None = None
    connect_id: str = ''


class GitHubLinkOut(Schema):
    """`repo` is echoed in the GRANT's casing, not the caller's — that is the string now
    stored, and a surface that reprints what it sent would show a repo we did not save."""

    repo: str
    connection_id: int


class GitHubDisconnectOut(Schema):
    """WHAT WAS DESTROYED, counted, because the route is idempotent and the caller cannot see
    the other projects it reached into. It is also the number the surface repeats back after
    the fact — a dialog that said "2 projects" and a result that removed 1 would be the same
    class of lie the dialog was written to stop."""

    removed_projects: int
    account_removed: bool


class GitHubUseGrantOut(Schema):
    connection_id: int
