from django.conf import settings
from django.db import models
from django.db.models.functions import Lower

from core.models import TimestampedModel

from ... import this_computer

DEFAULT_TOOLS = ['read', 'ls', 'grep', 'find']


def _default_tools():
    return list(DEFAULT_TOOLS)


def _every_source():
    return {'ids': None, 'change': []}


class Agent(TimestampedModel):
    """A persistent one-job agent for a cloud project. Its turns run on the project's box
    (`HostWork` kind `agents`, host_agent/agent_unit.py) with the desktop's runtime; the same
    fields and wire shape as the desktop's `agents` table, so one frontend serves both."""

    #: Every agent belongs to a workspace. Nullable only so the upgrade can fill it in; code
    #: always sets it (`execution.of_agent` reads it for an agent with no project).
    workspace = models.ForeignKey(
        'Workspace', null=True, blank=True, on_delete=models.CASCADE, related_name='agents'
    )
    #: None: the agent works in a scratch folder of its own on its box (`execution`). Deleting
    #: the project asks first: its agents are deleted with it or kept without it (`api.projects`).
    project = models.ForeignKey(
        'Project', null=True, blank=True, on_delete=models.SET_NULL, related_name='agents'
    )
    #: "Runs on": the box an agent with no project runs on; None = the workspace's default.
    box = models.ForeignKey(
        'WorkerHost', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    name = models.CharField(max_length=200)
    instructions = models.TextField(blank=True, default='')
    #: Blank = the provider's default model / the project's first connected provider.
    model = models.CharField(max_length=200, blank=True, default='')
    provider = models.CharField(max_length=60, blank=True, default='')
    effort = models.CharField(max_length=20, blank=True, default='')
    tools = models.JSONField(default=_default_tools)
    #: May its sandbox reach the internet (filtered: never the box's own network).
    network = models.BooleanField(default=True)
    #: Off: it runs straight on the box (as the box's user), not in a container.
    sandbox = models.BooleanField(default=True)
    #: On: each chat works in its own git worktree and branch (agents_core/worktrees.py).
    worktree = models.BooleanField(default=False)
    #: Its own rules ahead of the built-in ones: [{pattern, action: allow|ask|block}].
    rules = models.JSONField(default=list, blank=True)
    # When a rule would ask: 'ask' the person, 'auto' (the decision model allows what it is sure is
    # routine, devtools/decide.py), or 'all' (allow; only block rules stop a call).
    approvals = models.CharField(max_length=8, default='ask')
    #: The last chat number handed out; a new chat takes the next.
    session = models.PositiveIntegerField(default=0)
    #: Chats the person renamed: {session: title}.
    titles = models.JSONField(default=dict, blank=True)
    #: When it looks for work on its own: a five-field cron in `proactive_tz`; '' = off
    #: (agents_core.routing.check_proactive). Fired by beat (`devtools.tasks.fire_agent_schedules`);
    #: `proactive_at` is the last one.
    proactive = models.CharField(max_length=100, blank=True, default='')
    proactive_tz = models.CharField(max_length=64, blank=True, default='')  # IANA; '' = UTC
    proactive_at = models.DateTimeField(null=True, blank=True)
    # Its memory, {path: text} (agents_memory.py): its box writes it into a folder before each turn.
    memory = models.JSONField(default=dict, blank=True)
    memory_pending = models.JSONField(default=list, blank=True)
    curated_at = models.DateTimeField(null=True, blank=True)  # its skills' last tidy
    #: The GitHub repositories it works on, ['owner/name']; empty = its project's, if any
    #: (`agents_github.repos`).
    repos = models.JSONField(default=list, blank=True)
    #: The connected sources it may ask (`agents_sources`): `ids` None = every one, those connected
    #: later too; `change` = the ids it may change things in, each change asked first.
    sources = models.JSONField(default=_every_source, blank=True)
    #: Desktop only, no project: the folder on this computer it works in; '' = its scratch folder.
    workdir = models.CharField(max_length=1024, blank=True, default='')
    template = models.CharField(max_length=60, blank=True, default='')
    #: `template` of the ready-to-chat agent the app makes itself (`agents_here.ensure_general`):
    #: the project card leaves it off its agents line, since nobody chose it.
    GENERAL = 'general'
    template_version = models.PositiveSmallIntegerField(null=True, blank=True)
    #: Desktop only: the hosted workspace it belongs to (`this_computer`).
    cloud_workspace_id = models.PositiveBigIntegerField(
        null=True, blank=True, db_index=True, default=this_computer.tag
    )

    class Meta:
        ordering = ['-id']
        constraints = [
            # Per hosted workspace on this computer (`this_computer`); NULL on hosted.
            models.UniqueConstraint(
                Lower('name'),
                'workspace',
                condition=models.Q(cloud_workspace_id__isnull=True),
                name='agent_name_unique_in_workspace',
            ),
            models.UniqueConstraint(
                Lower('name'),
                'workspace',
                'cloud_workspace_id',
                condition=models.Q(cloud_workspace_id__isnull=False),
                name='agent_name_unique_in_cloud_workspace',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.name} (workspace {self.workspace_id}, project {self.project_id})'
