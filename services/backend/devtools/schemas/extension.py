"""Chrome extension ingest (docs/CHROME_EXTENSION_ARCHITECTURE.md §2.2).

RESPONSES ONLY, deliberately. There is no `ExtensionBuildRequest` here and its absence
is the design, not an omission: the packet is a CLOSED ENVELOPE around OPEN PAYLOADS
(memo §1.1), and the route must persist the bytes it received VERBATIM. A ninja Schema
gives you one of two wrong things — it drops the fields it has never heard of (which
throws away the corpus the whole feature is built to accumulate), or it keeps them in
`__pydantic_extra__` and you now maintain a second, subtly different representation of
the same bytes. So the envelope is validated by hand in `extension_ingest.py`, against a
short explicit list, and the raw dict is what gets stored.
"""

from typing import Literal

from ninja import Schema


class ExtensionWarningOut(Schema):
    """Never an error. Everything the backend disagrees with — an unknown field, an
    unknown mode, a client older than the floor — arrives here on a 202 rather than as a
    400, because a hard reject on an auto-updating client that failed to auto-update is
    a designer who thinks the product is broken (memo §5.1)."""

    code: str
    detail: str = ''
    # Where in the packet, when it is about a specific place ('entries[3].mode').
    at: str = ''


class ExtensionRouteOut(Schema):
    route_id: str
    path: str
    entry_ids: list[str] = []


class ExtensionBuildAcceptedOut(Schema):
    build_id: str
    status: str = 'accepted'
    routes: list[ExtensionRouteOut] = []
    warnings: list[ExtensionWarningOut] = []
    poll: str = ''


class ExtensionMarkOut(Schema):
    """One ledger row on the poll (EVIDENCE_THROUGH_PLAN §4): the per-mark outcome the
    panel renders, so "3 of 4 changed — why" is answerable without opening GitHub.

    `key` is the mark's `entry_ref`; `outcome` is the ledger state (pending / placed /
    could_not_place / no_outcome, plus the historical resolver-era states on old
    builds); `label` is the designer's own note or the mark described, ~80 chars."""

    key: str = ''
    mode: str = ''
    label: str = ''
    outcome: str = ''
    reason: str = ''
    commit: str = ''


class ExtensionBuildStatusOut(Schema):
    """What `poll` returns. The 202 hands out a poll URL, so this shape is the other half
    of that promise — without it the API advertises an endpoint it does not serve.

    Deliberately NOT a superset of the packet: polling answers "where is my build", and a
    client that needs the packet back has the packet. Streaming was decided against (the
    docs' poll-not-SSE call), so this is the whole status surface."""

    build_id: str
    status: str
    routes: list[ExtensionRouteOut] = []
    warnings: list[ExtensionWarningOut] = []
    created_at: str
    updated_at: str
    # WHERE TO SEND THE DESIGNER. The extension's `See the build ↗` opens the workflow run
    # in the app, and needs both halves: the project scopes the URL, the run selects what to
    # show. Neither is on the 202 and neither could be — at that instant the run does not
    # exist yet; it is created in `_dispatch`, after the response has gone.
    project_id: int = 0
    # None is a REAL ANSWER, not a missing one, and it has two causes that the link treats
    # identically: the run has not been created yet (poll again), or the project has no
    # active Pointer workflow, so the build ran down the arc's own celery task and no
    # WorkflowRun row was ever written. Both mean "open the Workflows tab, no run selected".
    run_id: int | None = None
    # WHAT THE BUILD DID, which is not the same question as whether it ran. A build whose
    # every mark came back class C is `done` with five green nodes — the arc skipped
    # honestly — and a designer watching only the status sees success and receives nothing.
    changed: int = 0
    asked: int = 0
    skipped: int = 0
    # The pull request the queued changes ended in, once the runner has opened it. Empty
    # until then, and empty forever for a build that queued nothing: the arc finishes
    # minutes before the PR exists, so this is resolved per poll rather than stamped once.
    pr_url: str = ''
    # The audit surface (memo §3.3). On the poll because a designer who cannot open the
    # repo still has to be able to read what was changed and why.
    pr_body: str = ''
    # Plain language, never a traceback: a build that did nothing must say why without a
    # developer having to look at logs.
    failure_reason: str = ''
    # THE LEDGER, one entry per mark. Additive: an old client that never reads it is
    # unaffected; the panel renders it as the per-mark outcome list.
    marks: list[ExtensionMarkOut] = []
    # WHICH PLANE THIS BUILD RUNS ON (project.execution_mode == 'local'). The panel's
    # "See the build ↗" opens the WEB app's Workflows tab, which is the wrong door for a
    # desktop-local project — its run lives in the desktop app. Additive and defaulted:
    # an older backend never sends it and the panel keeps its current behavior.
    local: bool = False


class ExtensionQuestionOut(Schema):
    """One picture-based multiple choice (plan §8.4).

    `options` is left as a raw list rather than a nested Schema on purpose — it is
    plans_core's normalized shape plus a `preview`, and the preview's interior is the
    packet's own open payload (asset ids, rects, whatever a later client adds).

    THERE IS NO FREE-TEXT FIELD, here or on the way back in. The designer has left the
    page; a question they cannot answer from a notification is one this API refuses to
    carry."""

    question_id: str
    entry_id: str = ''
    route_id: str = ''
    text: str = ''
    options: list = []
    status: str = 'open'
    # What happens if this is never answered — stated up front, so expiry has a defined
    # behaviour that lands in the PR body instead of being a silent drop.
    on_no_answer: str = ''
    undeliverable_reason: str = ''
    amend_ticket_id: str = ''


class ExtensionAnswerIn(Schema):
    """The whole answer: which option. Two fields would already be one too many."""

    option_id: str


class ExtensionTokenMintRequest(Schema):
    # Cosmetic ("Work Chrome"); never an identity — see ExtensionToken's docstring.
    label: str = ''


class ExtensionTokenOut(Schema):
    """The ONLY response that ever carries the plaintext token. Sent once, at mint,
    with Cache-Control: no-store, and never logged."""

    token: str
    token_prefix: str
    label: str = ''
    expires_at: str
    # WHOSE ACCOUNT THIS TOKEN ACTS AS, and the one field on this schema that is not about
    # the credential itself. The panel says "Signed in as <this>" before a designer's marks
    # open a pull request, and it used to say the LABEL — which is caller-chosen and
    # cosmetic, so every install read "Signed in as Chrome extension". Only the server knows
    # the answer, so only the server may state it.
    #
    # WIDENING THIS RESPONSE IS SAFE HERE, and the reason is narrow enough to be worth
    # writing down: the value is derived from `request.user`, never from a lookup key, and
    # the recipient is that same user proved by the session that minted the token. It tells
    # them their own sign-in name — no secret, no hash, no prefix — and it rides the one hop
    # the token already rides. `ExtensionTokenRow` (the listing, and whoami) deliberately
    # does NOT get it: identity on every row of every read is a different trade.
    account: str = ''


class ExtensionTokenRow(Schema):
    id: int
    token_prefix: str
    label: str = ''
    created_at: str
    last_used_at: str | None = None
    expires_at: str


class ExtensionSiteOut(Schema):
    """WHICH PROJECT OWNS THE TAB — the answer to `/extension/site/`, which the extension
    asks on every tab switch so its panel can say what a Build would do before one is run.

    `github_repo` is the point of this response, not `project_name`. `Project.name` is free
    text a human typed and routinely reads "Website redesign" while the pull request opens
    in `acme/web-app`; a designer confirming which repo is about to receive their marks
    cannot check that against a display name. The panel renders `owner/repo` and falls back
    to `project_name` only when the repo is empty (a local-only project), which is why both
    are here and neither is enough alone.

    NOTHING ELSE MAY JOIN THEM. Every field is a fact the caller has already proved they may
    see by resolving the origin; a count, a status or a member list would be a new
    disclosure riding a probe that fires on every tab.
    """

    project_id: int
    project_name: str = ''
    # Empty for a project with no repo connected yet — the panel falls back to the name.
    github_repo: str = ''
    default_branch: str = 'main'


class ExtensionBranchesOut(Schema):
    """WHAT THE BRANCH PICKER MAY OFFER — the answer to `/extension/branches/`, asked when a
    designer opens the picker beside "Opens a PR against <branch>", and again as they type.

    A 200 ALWAYS MEANS "GitHub answered". A fetch that could not happen is a 409 (no GitHub
    connection on this project) or a 502 (GitHub did not answer), each with a `detail` the
    panel shows — never an empty `branches`, which is reserved for the honest and much
    rarer "GitHub answered, and nothing matched". The panel has to be able to tell "we could
    not ask" from "there is nothing to show", and one shape cannot say both.

    `truncated` means `branches` is a PREFIX of the truth. On the UNFILTERED reply that is
    still an inference — the 300-branch cap was hit, or a page failed after earlier ones
    landed — and `total` stays 0, because a capped REST list cannot count what it did not
    fetch. On a SEARCH (`match: 'substring'`) it is EXACT: `total` is GitHub's count of the
    matches over the whole repo, and `truncated` is simply `len(branches) < total`. That
    difference is the whole point of the field. The bug this route was written to fix was a
    picker saying "this repo has 300" about a repo with five thousand branches, which was
    only ever reachable because a capped page was the only thing it could count.
    """

    # The current target first, then the rest — on the UNFILTERED reply only. The target is
    # included even when GitHub has never heard of it: it is what the panel is already
    # showing, so a list without it has no row for "leave it as it is". A search reply
    # prepends nothing, because a row that does not match what was typed is a control that
    # opens the pull request against a branch nobody asked for.
    branches: list[str]
    # The origin row's branch, falling back to the project's — the same precedence as
    # ExtensionSiteOut.default_branch, and for the same reason (see it). Sent on a search
    # reply too: it is still where the build lands if the designer picks nothing.
    default_branch: str = 'main'
    truncated: bool = False
    # WHICH QUESTION THIS LIST ANSWERS. `query` echoes the `q` that produced it, so a reply
    # that arrives after the designer typed another letter is identifiable rather than
    # merely late — without it a stale list and a fresh one are byte-indistinguishable by
    # content, and the panel has nothing but its own generation counter to go on.
    query: str = ''
    # 'all' — no filter, the repo's branches up to the cap — or 'substring', GitHub's
    # GraphQL `refs(query:)` over the whole repo. NOT a bool, because a third question is
    # imaginable and a bool could not name it: 'prefix' was one, and it was retired the day
    # a live probe showed `refs(query:)` matches mid-name and case-insensitively, which is
    # the same question the panel's local filter asks.
    # A LITERAL, NOT A STRING: this schema only ever CONSTRUCTS these two values, so a third
    # one is a bug and should fail loudly here rather than reach a panel that reads anything
    # it does not recognise as 'unfiltered'. The extension's mirror of this field stays a
    # plain string on purpose — it is parsed from untrusted JSON, so a union type there would
    # be a claim about what arrived rather than a check on it.
    match: Literal['all', 'substring'] = 'all'
    # HOW MANY MATCHES EXIST, not how many were sent — GraphQL's `totalCount` over the whole
    # repo, on a search reply only. 0 on an unfiltered one, which counts nothing: that is
    # the absence of a count and not a claim that the repo is empty, and the panel reads it
    # only when `match` says 'substring'.
    total: int = 0


class SiteOriginCreate(Schema):
    """Claim one deployed origin for a project (§2.1).

    A REQUEST schema in a file whose docstring says "responses only" — and it is not the
    exception that undoes that rule. The closed-envelope/open-payload argument above is
    about the BUILD PACKET, whose whole job is to carry fields this backend has never
    heard of. A domain claim is the opposite kind of object: two known scalars typed by a
    human into a form, where an unrecognised field is a typo and not a future feature.
    """

    origin: str
    # The branch extension builds for this domain default to (plan D4). Blank means
    # 'main'; the extension may still override per build.
    default_branch: str = ''


class SiteOriginOut(Schema):
    id: int
    origin: str
    default_branch: str
    # NULL until a DNS/meta-tag challenge actually proved ownership. v1 never sets it,
    # so the UI can say "claimed" honestly rather than implying "verified".
    verified_at: str | None = None
    created_at: str


class ExtensionAssetOut(Schema):
    """The reply to a crop upload, and the ONE thing the client is waiting for.

    `delivery` is what the extension writes back onto `intent.image.delivery`, flipping it
    from `'pending_upload'` to `'delivered'`. Without a field that says so, a packet that
    references an asset id nobody uploaded reads exactly like one whose pixels are sitting
    in storage — and a resolver cannot tell a captured crop from an arrived one.

    `verified` is deliberately separate from success: an `http://` page has no
    `crypto.subtle`, sends the literal `unavailable:no-subtle-crypto`, and its upload is
    ACCEPTED and unverified. Collapsing the two would make every plain-http dev server
    undeliverable; hiding the distinction would let "stored" be read as "checked".
    """

    build_id: str
    asset_id: str
    delivery: str = 'delivered'
    bytes: int = 0
    media_type: str = ''
    verified: bool = False
    # The authenticated read path. NOT a public URL — nothing outside a token holder can
    # fetch it, which is why extension_pr.py cannot embed a crop in a GitHub PR body.
    url: str = ''


class ExtensionProjectOut(Schema):
    """ONE ROW OF THE PANEL'S PROJECT PICKER — the answer to `/extension/projects/`,
    asked when a designer opens the picker on a site no project has claimed yet.

    DELIBERATELY NOT `ProjectOut`. That schema carries 21 fields — workspace ids,
    ownership, execution mode, harness — and this list is read by a bearer token to
    render a name in a 352px-wide panel. Reusing it would ship a workspace's full
    project records to satisfy a display string, and every field added to `ProjectOut`
    later would silently join the disclosure.

    The four fields are exactly `ExtensionSiteOut`'s, and that is the point: the panel
    then has ONE shape for "a project" whether it learned about it by resolving the
    current origin or by listing candidates to claim it. Two shapes would mean two
    renderers and a chance for them to disagree about which string names the project.
    """

    id: int
    name: str = ''
    # Empty for a project with no repo connected yet — the panel falls back to the name,
    # the same fallback `ExtensionSiteOut` documents.
    github_repo: str = ''
    default_branch: str = 'main'


class ExtensionSiteOriginCreate(Schema):
    """Attach the tab's origin to one of the caller's projects, from the panel.

    A REQUEST schema, for the same reason `SiteOriginCreate` above is one: a domain
    claim is two known scalars, where an unrecognised field is a typo and not a future
    feature.

    NO `default_branch`, unlike `SiteOriginCreate`. The panel has no branch UI at claim
    time, so any value it sent would be a guess — and a stored guess OUTRANKS the
    project's real default on every read (`origin_row.default_branch or
    project.default_branch`). Omitting the field leaves it blank, which means "follow
    the project" and keeps tracking it when the project's default changes later.

    `project_id` IS taken from the body here, which `ExtensionTokenAuth`'s docstring
    forbids for the build path. The difference is what the id is being trusted for: on a
    build, the origin is the authorization subject and a body-supplied project would
    bypass it, so the project must be DERIVED. Here the caller is asserting which of
    their own projects to attach to — a fact only they know — and the id is checked
    against `Project.access_q(user)` before anything is written, so it selects among
    what they may already reach and can never widen it.
    """

    project_id: int
    origin: str


class ExtensionOriginTakenOut(Schema):
    """The 409 from `/extension/site-origins/` — the sentence, plus WHO holds it.

    `detail` is the same access-aware sentence the web app's claim returns, and the panel
    renders it verbatim rather than authoring its own: there is one place that decides how
    much a refusal may say about a workspace the caller cannot see, and it is the backend.

    `error` exists because the panel must decide whether to draw a recovery control, and
    that decision CANNOT be made by reading `detail`. Pattern-matching the prose would
    work until the first time someone rewords the copy, at which point the button silently
    stops appearing and no test fails. `origin_claimed_mine` means the holder is a project
    the caller can reach, so "Open Site origins" is a real next step;
    `origin_claimed_other` means it is not, and the panel deliberately offers nothing —
    a control the user cannot act on is a dead end wearing a button.
    """

    detail: str
    error: Literal['origin_claimed_mine', 'origin_claimed_other']
