"""A Stream is a durable RunSession (auto_close=False). These schemas are the UI
surface; the model stays "RunSession".

Also here: the Changes pane and the runner-facing merge-op lifecycle.

Moved verbatim out of devtools/api/__init__.py; re-exported from devtools.schemas.
"""

from ninja import Schema


class StreamOut(Schema):
    id: int
    name: str
    status: str  # active | closed (closed == archived/shipped)
    base_branch: str
    merge_state: str  # idle | syncing | conflict | shipping | shipped | shipped_to_branch
    behind_count: int  # # of changes on the TARGET branch since this stream last synced
    conflict_detail: str  # plain-language overlap description when merge_state == conflict
    conflict_options: list[str]  # plain-language choices the user can pick
    merge_note: str = (
        ''  # plain-language reason the last merge-op (e.g. ship) didn't complete; '' when clean
    )
    ticket_count: int
    done_count: int
    running: bool  # a run is currently in-flight for this stream
    created_at: str
    closed_at: str | None = None  # set when the stream closed (shipped/archived); null while active
    # FB-3: the branch this stream Syncs onto / Ships into (resolved — falls back to the project
    # default when unset), the project default, and whether they differ (a non-default target X).
    # Lets the UI render "X → main" and the "landed on X, not yet in main" gap.
    target_branch: str = ''
    default_branch: str = ''
    is_branch_target: bool = False
    # FB-27/FB-30: True ⇒ base_branch is the user's own branch (varic commits onto it and
    # delivers by PR) rather than a varic-minted runner/stream-<id>.
    user_owned_branch: bool = False
    # FB-27 Phase 4: when the user ADOPTED this branch — and therefore that varic minted it.
    # null ⇒ never adopted. The UI needs the distinction `user_owned_branch` cannot make:
    # ownership can be handed BACK only for a ref varic created, so this is what says whether
    # to offer that at all.
    branch_adopted_at: str | None = None
    # A ship that stopped short of the remote, in one sentence ("Shipped on this computer
    # only: main is 1 commit ahead of origin/main and was not pushed. ..."). '' = a plain ship.
    ship_note: str = ''
    # Finished tickets whose work is not on GitHub (TicketRow.delivery_state == 'failed').
    undelivered_count: int = 0
    # Finished tickets no reviewer reached a verdict on (TicketRow.review_note != '').
    # They are in `done_count` too: the work is done, it was not reviewed.
    unreviewed_count: int = 0
    # A queued ticket here is held by the workspace's issue-key rule: why ('' = none is).
    held_reason: str = ''
    # Held because its branch predates the key, with a refused delivery: `{ticket_id, branch}`
    # to push it under that keyed name (`deliver-as`). None otherwise.
    keyed_push: dict | None = None
    # The workstream's implementing issue, or None: `{key, url, title, in_branch}`. None means
    # no issue UI anywhere. `in_branch` False = linked after the branch was named.
    issue: dict | None = None
    # Set on the create response only: the tracker did not answer, so the workstream was
    # created without the issue it asked for (or with the typed key unchecked). '' = none.
    notice: str = ''
    # Built by chatting: `{agent_id, session, shipped, ships, busy, error}` of its chat.
    # `shipped`: the last Ship's `{sha, at, pr_url}`, None before one. `ships`: what Ship does,
    # 'pr' (push and pull request) or 'branch'. `busy`: 'revert' or 'ship' while the box does
    # one, else None. `error`: why the last one did not happen, '' when it did.
    # None = built from tickets.
    build: dict | None = None


class StreamCreate(Schema):
    name: str
    target_branch: str | None = (
        None  # FB-3: non-default branch to target; None/'' ⇒ project default
    )
    # FB-27/FB-30: a branch the user already has, to be used as the stream's WORK branch. None/''
    # ⇒ varic mints runner/stream-<id> (unchanged default). Must differ from the target branch.
    work_branch: str | None = None
    # Optional issue key (`UF-1394`). Given here it can land in the branch, which is named now.
    issue_key: str | None = None
    # True: create a new issue in the workspace's tracker for it (`trackers.attach`).
    create_issue: bool = False
    # True: built by chatting (`workstream_chat`), not from tickets.
    chat: bool = False


class StreamUpdate(Schema):
    name: str | None = None
    # How a chat-built workstream asks before a step: ask, auto or all.
    approvals: str | None = None
    # NOTE (FB-3): target_branch is deliberately absent — the target is chosen once at creation
    # and is immutable ("empty-stream only"). Any target_branch sent to PATCH is ignored.
    # NOTE (FB-27 Phase 4): so is work_branch / user_owned_branch. Who owns the branch decides
    # what git the runner is allowed to run on it, so it changes through its own endpoint
    # (`POST /streams/{id}/branch-ownership/`) with its own refusals — never as a field
    # riding along on a rename, where a client that echoes back a whole StreamOut would flip
    # it by accident.


class StreamBranchOwnership(Schema):
    """FB-27 Phase 4: hand a stream's work branch over to the user, or back to varic.

    `user_owned=True` is ADOPTION: the branch varic minted for this stream becomes the user's,
    and from the next claim varic attaches to it without `-B`, merges instead of rebasing, and
    delivers by pull request. `user_owned=False` is RELEASE, allowed only for a branch varic
    minted and the user adopted (see api_streams_adopt.py for why the asymmetry)."""

    user_owned: bool


class PromoteStreamRequest(Schema):
    name: str | None = None  # stream name; defaults to the conversation title or 'New workstream'
    target_branch: str | None = (
        None  # FB-3: non-default branch to target; None/'' ⇒ project default
    )
    work_branch: str | None = None  # FB-27/FB-30: see StreamCreate.work_branch


class PromoteStreamOut(Schema):
    stream: StreamOut
    seed_conversation_id: str  # the new stream-scoped conversation, seeded with a summary


class BranchesOut(Schema):
    default_branch: str
    branches: list[str]  # FB-3: default first, then the rest; a stream target picks one


# The Changes pane: what a stream has actually changed, as a file list + lazily-fetched
# per-file patches. Shapes are SHARED with the orchestrator's local twin (services/
# orchestrator) — a field added on one side must be added on the other or the same stream
# renders differently in cloud vs desktop.
class ChangedFileOut(Schema):
    path: str
    old_path: str = ''  # set only on rename; '' otherwise
    status: str  # added | modified | removed | renamed (OUR vocabulary, mapped from GitHub's)
    additions: int
    deletions: int
    binary: bool = False
    patch_available: (
        bool  # false for binary / over-cap files — the UI must not offer a row it cannot fill
    )


class StreamChangesOut(Schema):
    base_ref: str  # the ref we diff FROM (the stream's target / project default)
    head_ref: str  # the ref we diff TO (the stream's WORK branch — see stream_changes docstring)
    head_sha: str  # consistency stamp; the file fetch 409s when it no longer matches
    state: str  # ready | empty | shipped | unavailable
    detail: str = ''  # user-facing plain-language reason when state != 'ready'
    files: list[ChangedFileOut]
    additions: int
    deletions: int
    files_truncated: bool
    files_total: (
        int  # the true count of changed files; `files` may carry fewer (GitHub's own cap is 300)
    )
    compare_url: str = ''  # GitHub compare URL; '' when the repo isn't known


class FilePatchOut(Schema):
    path: str
    patch: str  # unified diff hunk text, GitHub-native
    truncated: bool
    head_sha: str


class StaleHeadOut(Schema):
    """409 body for the file fetch: the stream moved under the open pane. Carries the NEW
    sha so the client can offer a reload instead of rendering a patch from a dead head."""

    head_sha: str
    detail: str


class AssignStreamRequest(Schema):
    stream_id: int | None = None  # null = move the ticket back to General


class ResolveConflictRequest(Schema):
    choice: str  # the plain-language option the user picked


# Runner-facing merge-op lifecycle (mirrors the rulebook-scan lifecycle).
class MergeOpOut(Schema):
    op: str  # 'sync' | 'ship' | 'deliver'
    stream_id: int
    base_branch: str  # the stream's durable branch
    default_branch: str  # the repo's main branch to rebase onto / merge into
    conflict_choice: str = ''  # set when re-resolving after the user picked an option
    # FB-27/FB-30: base_branch is a ref the USER owns. The runner must merge the target INTO it
    # (never rebase it), deliver by PR (never fast-forward the target onto it), and never
    # auto-resolve a conflict on it. Only ever sent to a claimant advertising `user-branch`.
    base_branch_is_user_owned: bool = False
    # A4 follow-through (additive, defaulted, NO bump — the mark_results precedent): the
    # resolved harness dict, same shape as NextJobOut.harness, so the merge cell resolves
    # its conflict model per project instead of falling to the tier default. An old plane
    # that omits it leaves the runner on the DEFAULT_TIER baseline — behaviour unchanged.
    harness: dict | None = None
    # op == 'deliver' only (additive, defaulted): push `base_branch` and, in 'pr' mode, open
    # its pull request into `default_branch`, named from these. Only ever sent to a
    # claimant advertising `deliver`.
    delivery_mode: str = ''
    ticket_ids: list[str] = []
    ticket_titles: list[str] = []
    pr_title: str = ''
    # op == 'deliver' only (additive): push `base_branch` to GitHub under this name instead
    # ('' = the same name). Only ever sent to a claimant advertising `deliver-as`.
    deliver_as: str = ''
    # Who asked for the work, for the pull request's description (additive; '' = not known).
    requested_by: str = ''


class MergeOpResult(Schema):
    stream_id: int
    op: str  # echoed: 'sync' | 'ship'
    outcome: str  # 'synced' | 'conflict' | 'shipped' | 'delivered' | 'failed'
    behind_count: int = 0  # commits main is ahead after the op (0 when current)
    last_main_sha: str = ''  # main SHA the stream is now based on / merged into
    conflict_detail: str = ''  # plain-language overlap description (outcome=conflict)
    conflict_options: list[str] = []  # plain-language choices for the user
    note: str = ''
    pr_url: str = ''  # outcome=delivered: the pull request, '' in branch mode
    pr_note: str = ''  # why the connected account opened it and not Varic (additive)
    # op == 'deliver' (additive): why GitHub refused and its words (outcome=failed), and the
    # name the work went out under (outcome=delivered, only when pushed as `deliver_as`).
    failure_kind: str = ''
    server_text: str = ''
    delivered_as: str = ''
    # The `deliver_as` the op was claimed with, echoed: a result for another claim never
    # settles a newer rename. None = a runner that predates the echo (settles as before).
    deliver_as: str | None = None
