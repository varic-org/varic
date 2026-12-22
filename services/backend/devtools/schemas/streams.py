"""A workstream is a durable RunSession built by chatting; the model stays "RunSession"."""

from ninja import Schema


class StreamOut(Schema):
    id: int
    name: str
    status: str  # active | closed
    base_branch: str
    created_at: str
    closed_at: str | None = None
    # The branch this workstream ships into (the project default when unset), the project
    # default, and whether they differ.
    target_branch: str = ''
    default_branch: str = ''
    is_branch_target: bool = False
    # True: base_branch is the person's own branch, not one Varic named.
    user_owned_branch: bool = False
    # The workstream's implementing issue, or None: `{key, url, title, in_branch}`. None means
    # no issue UI anywhere. `in_branch` False = linked after the branch was named.
    issue: dict | None = None
    # Set on the create response only: the tracker did not answer, so the workstream was
    # created without the issue it asked for (or with the typed key unchecked). '' = none.
    notice: str = ''
    # `{agent_id, session, shipped, ships, busy, error}` of its chat.
    # `shipped`: the last Ship's `{sha, at, pr_url}`, None before one. `ships`: what Ship does,
    # 'pr' (push and pull request) or 'branch'. `busy`: 'revert' or 'ship' while the box does
    # one, else None. `error`: why the last one did not happen, '' when it did.
    build: dict | None = None


class StreamCreate(Schema):
    name: str
    # A non-default branch to ship into; None/'' = the project default.
    target_branch: str | None = None
    # A branch the person already has, used as the work branch; None/'' = Varic names one.
    # Must differ from the target branch.
    work_branch: str | None = None
    # Optional issue key (`UF-1394`). Given here it can land in the branch, which is named now.
    issue_key: str | None = None
    # True: create a new issue in the workspace's tracker for it (`trackers.attach`).
    create_issue: bool = False


class StreamUpdate(Schema):
    name: str | None = None
    # How the workstream asks before a step: ask, auto or all.
    approvals: str | None = None


class BranchesOut(Schema):
    default_branch: str
    branches: list[str]  # default first, then the rest


class AssignStreamRequest(Schema):
    stream_id: int | None = None  # null = no workstream
