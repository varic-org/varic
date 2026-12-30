from django.db import models

from core.models import TimestampedModel


class Workspace(TimestampedModel):
    """The tenancy boundary: every cloud project belongs to exactly one workspace,
    and every account belongs to at least one.

    Supersedes the short-lived Team model. Two differences carry all the weight:

    1. `slug` is GLOBALLY unique. Team names were unique per OWNER, so two people
       could each own an 'Acme' — which makes "type the name, we find it" ambiguous
       by construction. The slug is also what an invite link hangs off.
    2. Projects belong to the workspace instead of being shared INTO one, so
       Project.visibility has no successor — there is nothing to be private FROM.

    `created_by` is provenance, not power: it can leave, and ownership travels with
    the membership row's role, not with this column.
    """

    class JoinPolicy(models.TextChoices):
        # The safe default. Only an invite link or an admin puts you in.
        INVITE_ONLY = 'invite_only', 'Invite only'
        # Anyone with a VERIFIED address on a VERIFIED domain may ask; an admin approves.
        REQUEST = 'request', 'Request to join'

    class RunsOn(models.TextChoices):
        FLEET = 'fleet', 'The shared fleet'
        BOX = 'box', "The workspace's own boxes"
        #: Nothing sets this since the fleet was deleted (#811). Reads as FLEET everywhere; the
        #: one difference is that a box check-in never flips it.
        HELD = 'held', 'The shared fleet, held there by an operator'

    class OutsideAccess(models.TextChoices):
        ANYONE = 'anyone', 'Anyone who can reach the agent'
        MEMBERS = 'members', 'Only Varic members'

    class GitHubIdentity(models.TextChoices):
        VARIC = 'varic', 'Varic'
        ACCOUNT = 'account', 'Connected account'

    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=40, unique=True)
    created_by = models.ForeignKey(
        'auth.User',
        on_delete=models.SET_NULL,
        null=True,
        related_name='created_workspaces',
    )
    members = models.ManyToManyField(
        'auth.User',
        through='WorkspaceMembership',
        related_name='workspaces',
        # WorkspaceMembership has two FKs to User (`user` and `invited_by`), so the
        # join column has to be named or Django cannot guess which one is membership.
        through_fields=('workspace', 'user'),
    )
    # OFF unless an admin opts in. A workspace nobody opted in is invisible to
    # search, which is what keeps typed search from being a customer directory.
    discoverable = models.BooleanField(default=False)
    join_policy = models.CharField(
        max_length=12,
        choices=JoinPolicy.choices,
        default=JoinPolicy.INVITE_ONLY,
    )
    # Where a new project's work goes. The first box a workspace gets becomes it; an admin
    # changes it. SET_NULL: deleting the box leaves the workspace without one, never deleted.
    default_box = models.ForeignKey(
        'WorkerHost', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    # Where a project's work runs. 'box' hands it to each project's box; nothing but a
    # healthy box check-in flips it (`devtools/box_cutover.py`).
    runs_on = models.CharField(max_length=8, choices=RunsOn.choices, default=RunsOn.FLEET)
    # The model a project with none of its own runs on, and work with no project
    # (`devtools/ai_model.py`); '' = none chosen.
    model = models.CharField(max_length=200, blank=True, default='')

    # Naming is the WORKSPACE's (owner, 2026-12-15): every project in it names branches and
    # pull requests the same way and none overrides it. Templates over `branch_naming.py`'s
    # variables, validated at save; '' = the built-in default. Editing one affects the NEXT
    # workstream only — a branch already minted is never renamed.
    branch_template = models.CharField(max_length=200, default='', blank=True)
    # Rendered by `branch_naming.render_pr_title`; a caller gets a finished string.
    pr_title_template = models.CharField(max_length=200, default='', blank=True)
    # A commit message's head over {ticket} {type}; the subject follows it. '' = `{ticket}:`,
    # which is nothing without a key — the commit is then its subject (`commit_naming.py`).
    commit_template = models.CharField(max_length=200, default='', blank=True)
    # "Require an issue key" (`issue_key_rule.py`), off by default. On: work whose branch,
    # PR title or commits (`issue_key_required_in`) would lack a match is held.
    require_issue_key = models.BooleanField(default=False)
    issue_key_pattern = models.CharField(max_length=120, default='', blank=True)
    issue_key_required_in = models.JSONField(default=list, blank=True)
    # `{pattern, required_in}` a refused push said the repo wants, while the rule is off.
    issue_key_suggestion = models.JSONField(default=dict, blank=True)
    # The connected tracker issues are read and created in (`integrations.tracker` id, ''
    # = none) and where new ones go: a Jira project key, a Linear team, a repository.
    issue_tracker = models.CharField(max_length=40, default='', blank=True)
    issue_tracker_scope = models.CharField(max_length=200, default='', blank=True)
    # Varic filled the two above from the workspace's connections (or a member answered the
    # New-workstream dialog's one question), not an admin: a later fill may still replace them.
    issue_tracker_detected = models.BooleanField(default=False)
    # Workflows and agents may create and comment on issues in that tracker without a
    # per-run approval (the one ACT-tier capability, `agentbuilder.integrations.tracker`).
    agents_create_issues = models.BooleanField(default=True)

    # Who opens pull requests and posts comments, replies and reviews in every project here:
    # Varic's GitHub App (`devtools/varic_github.py`), so the person who connected GitHub can
    # review its work, or the connected account.
    github_identity = models.CharField(
        max_length=10,
        choices=GitHubIdentity.choices,
        default=GitHubIdentity.VARIC,
        db_default=GitHubIdentity.VARIC,
    )

    # Who agents answer when asked from outside the app (Slack, Teams, a webhook): anyone, or
    # only people linked to an active member here (`outside_people.allows`).
    outside_access = models.CharField(
        max_length=8,
        choices=OutsideAccess.choices,
        default=OutsideAccess.ANYONE,
        db_default=OutsideAccess.ANYONE,
    )

    class Meta:
        ordering = ['name', 'id']

    def __str__(self):
        return self.name
