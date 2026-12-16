"""Workspaces, their roster, and invitations.

Moved verbatim out of devtools/api/__init__.py; re-exported from devtools.schemas.
"""

from typing import Literal

from ninja import Schema


class WorkspaceOut(Schema):
    id: int
    name: str
    slug: str
    role: str
    status: str
    member_count: int = 0
    discoverable: bool = False
    is_active: bool = False
    # The default harness every project here runs unless it picks its own, and what work with
    # no project runs with. None: none chosen (the vendor built-in for what is connected).
    harness_id: str | None = None
    harness_name: str | None = None
    # What that harness runs, hashed (`team_pass.harness_rev`): the desktop mints its pass again
    # when the id OR this moves, so an edit reaches every member. '' with none chosen.
    harness_rev: str = ''
    # The team's GitHub as the pass lists it, hashed (`team_github.rev`): the desktop mints
    # again when it moves. '' with none connected.
    github_rev: str = ''
    # The team's databases as the pass lists them, hashed (`team_databases.rev`); '' for none.
    databases_rev: str = ''


class WorkspaceCreate(Schema):
    name: str
    slug: str | None = None
    discoverable: bool = False


class WorkspaceSearchOut(Schema):
    """Deliberately thin. A search hit is a stranger's view of a workspace, so it
    carries no member list, no owner, no project count — only enough to recognise
    the right one. `member_count` is bucketed for the same reason."""

    id: int
    name: str
    slug: str
    member_bucket: str
    join_policy: str


class WorkspaceMemberOut(Schema):
    user_id: int
    username: str
    email: str
    status: str
    joined_at: str


class WorkspaceInviteOut(Schema):
    id: int
    email: str
    invited_by: str = ''
    created_at: str
    expires_at: str
    expired: bool = False
    # Admin-only, and None once expired: the link is the invite, so it is handed out
    # only to someone who could have created it, and never when it is already dead.
    invite_url: str | None = None


class WorkspaceRosterOut(Schema):
    id: int
    name: str
    slug: str
    member_count: int
    is_admin: bool = False
    # Whether invitations actually leave by email. False on a self-host box with no
    # mail provider, where the copied link is the only way an invite reaches anyone.
    email_enabled: bool = False
    members: list[WorkspaceMemberOut] = []
    requests: list[WorkspaceMemberOut] = []
    invitations: list[WorkspaceInviteOut] = []


class InviteCreate(Schema):
    emails: list[str] = []


class InviteSkip(Schema):
    email: str
    reason: Literal[
        'already_member', 'already_invited', 'recently_invited', 'daily_limit', 'invalid_email'
    ]


class InviteBatchOut(Schema):
    invited: list[WorkspaceInviteOut] = []
    skipped: list[InviteSkip] = []


class InvitePublicOut(Schema):
    """What a signed-out holder of the link may read: whom it is for, and where."""

    email: str
    workspace_name: str
    inviter_name: str | None = None
    has_account: bool


class InviteJoinRequest(Schema):
    password: str


class WorkspacePatch(Schema):
    name: str | None = None
    discoverable: bool | None = None
    # '' clears it; None = not being updated.
    harness_id: str | None = None
