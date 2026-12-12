"""The config layer: a host-bound Connection and a reusable Skill.

Lifted out of `models.py` unchanged. The module a model
class lives in is not its identity — Django takes `app_label` from the containing app
config and `db_table` from that, so `agentbuilder_connection` / `agentbuilder_skill`
are untouched and no migration is generated. `models.py` re-exports both.

A LEAF: it imports nothing from its siblings. `decrypt`/`encrypt` travel WITH
`Connection.secret_config`, the one property that calls them.
"""

import json

from django.db import models

from core.models import TimestampedModel
from devtools import this_computer
from devtools.crypto import decrypt, encrypt


class Connection(TimestampedModel):
    """A named, host-bound connection to an external system (the 'Integrations'
    layer). Workspace-scoped: `project` NULL is the workspace's own connection; `project` set
    is a project's own AI account, which acts ahead of the workspace's (`credresolve`) -- never
    another project's. An integration is the workspace's alone. Workflow nodes reference a Connection by id — never by credentials — so the
    WorkflowDefinition stays portable/secret-free and the same workflow can run against e.g.
    prod-db vs analytics-db by swapping the connection.

    `public_config` holds non-secret fields (host, db name, region…) and is returned
    by the API as-is. Secrets (password, token, private key) live in `secret_config`,
    Fernet-encrypted at rest (devtools.crypto) — NEVER returned by the API and NEVER
    placed in a workflow. The API exposes only which secret keys are *set*.
    """

    owner = models.ForeignKey(
        'auth.User', on_delete=models.CASCADE, related_name='agent_connections'
    )
    workspace = models.ForeignKey(
        'devtools.Workspace',
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='agent_connections',
    )
    project = models.ForeignKey(
        'devtools.Project',
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='agent_connections',
    )

    integration = models.CharField(
        max_length=40
    )  # 'database','github','cloudwatch','sentry','slack','gdrive'
    name = models.CharField(max_length=120)
    public_config = models.JSONField(default=dict, blank=True)
    secret_config_enc = models.BinaryField(null=True, blank=True)

    #: Whether this connection may be SPENT. A SECOND AXIS, never another value of the state
    #: vocabulary: a turned-off connection is still valid, and folding "off" into `state`
    #: would make turning it back on mean "turn it on and find out".
    #:
    #: A COLUMN, not a `public_config` key, and the reason is not the one first written down.
    #: The original note said `public_config` is replaced wholesale by the update route, so a
    #: form save would silently switch a connection back on — that has not been true since the
    #: reserved-key merge landed (2026-09-07): `PUBLIC_CONFIG_KEYS` survives an edit on both
    #: planes, and `enabled` could have joined it. The reasons that DO hold: the resolver would
    #: parse a JSON blob on every row to answer a boolean, nothing could query or index it, and
    #: a typed column cannot be half-written by a client that sends `public_config` at all.
    #:
    #: Turning off is not removing. Remove destroys the secret; this keeps the address, the
    #: config and the encrypted bytes, and `credentials_core.resolve` refuses to spend the row.
    enabled = models.BooleanField(default=True)
    #: Slack's own app (Socket Mode): when its listener last said it was connected, and why it
    #: is not, as `devtools.agents_socket` records them. Columns, not `public_config`, so the
    #: listener's heartbeat never races a form save of the row.
    listened_at = models.DateTimeField(null=True, blank=True)
    listen_error = models.CharField(max_length=300, blank=True, default='')
    #: Desktop only: the hosted workspace it belongs to (`this_computer`); NULL on hosted.
    cloud_workspace_id = models.PositiveBigIntegerField(
        null=True, blank=True, db_index=True, default=this_computer.tag
    )

    class Meta:
        ordering = ['integration', 'name']
        verbose_name_plural = 'connections'
        constraints = [
            # A workspace holds ONE GitHub connection and ONE Slack team (R617); on this
            # computer, each hosted workspace does (`this_computer`).
            models.UniqueConstraint(
                fields=['workspace', 'integration'],
                condition=models.Q(
                    project__isnull=True,
                    integration__in=['github', 'slack'],
                    cloud_workspace_id__isnull=True,
                ),
                name='one_github_or_slack_per_workspace',
            ),
            models.UniqueConstraint(
                fields=['workspace', 'cloud_workspace_id', 'integration'],
                condition=models.Q(
                    project__isnull=True,
                    integration__in=['github', 'slack'],
                    cloud_workspace_id__isnull=False,
                ),
                name='one_github_or_slack_per_cloud_workspace',
            ),
        ]

    # --- decrypt-on-access: never cache plaintext on the instance ---
    @property
    def secret_config(self) -> dict:
        if not self.secret_config_enc:
            return {}
        try:
            return json.loads(decrypt(bytes(self.secret_config_enc)))
        except Exception:
            return {}

    @secret_config.setter
    def secret_config(self, value):
        self.secret_config_enc = encrypt(json.dumps(value or {})) if value else None

    def save(self, *args, **kwargs):
        # A project's row belongs to the project's workspace: every creator gets that for free.
        if self.workspace_id is None and self.project_id is not None:
            self.workspace_id = self.project.workspace_id
        super().save(*args, **kwargs)

    def __str__(self):
        return f'Connection {self.pk} {self.integration}:{self.name!r}'


class McpOAuthClient(TimestampedModel):
    """One dynamic client registration (RFC 7591) at an MCP sign-in server, cached for the
    whole install: every connection that signs in to `issuer` from `redirect_uri` shares it.
    Not workspace-scoped on purpose — a registration names varic, not a person, and holds no
    grant. `created_at` is when it was registered. A server that later answers
    `invalid_client` has forgotten it: the row is deleted and registered again
    (`agentbuilder.mcp_oauth.store`)."""

    issuer = models.URLField(max_length=500)
    redirect_uri = models.URLField(max_length=500)
    client_id = models.CharField(max_length=300)
    #: Only when the server insisted on a confidential client; varic asks for a public one.
    client_secret_enc = models.BinaryField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['issuer', 'redirect_uri'], name='one_mcp_client_per_redirect'
            )
        ]

    @property
    def client_secret(self):
        return decrypt(bytes(self.client_secret_enc)) if self.client_secret_enc else None

    @client_secret.setter
    def client_secret(self, value):
        self.client_secret_enc = encrypt(value) if value else None

    def __str__(self):
        return f'McpOAuthClient {self.issuer} {self.redirect_uri}'


class Skill(TimestampedModel):
    """A reusable instruction set ('skill') a user uploads or edits — markdown body
    — that agent nodes select. Workspace-scoped and secret-free: every workflow in the
    workspace's projects sees it (`skills_for`). `project` is where an older row was made;
    deleting that project keeps the skill. The same idea as the review profiles, but
    user-authored and shareable across workflows."""

    owner = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='agent_skills')
    workspace = models.ForeignKey(
        'devtools.Workspace',
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='agent_skills',
    )
    project = models.ForeignKey(
        'devtools.Project',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='agent_skills',
    )

    name = models.CharField(max_length=120)
    description = models.CharField(max_length=300, blank=True, default='')
    body = models.TextField(blank=True, default='')  # the markdown skill content
    # What the skill hands back: "field" / "field:type" strings, [] for plain text.
    # Mirror of orchestrator `skills.returns` (local schema v29). Read by
    # `run_builder._skill_returns`: it decides whether the step is a reviewer and becomes
    # the JSON contract the model is held to. The column existed for one commit before
    # anything read it, and the comment here claimed a fork that had already closed —
    # so it now says what is true rather than what was true when it was written.
    returns = models.JSONField(default=list, blank=True)
    #: Desktop only: the hosted workspace it belongs to (`this_computer`); NULL on hosted.
    cloud_workspace_id = models.PositiveBigIntegerField(
        null=True, blank=True, db_index=True, default=this_computer.tag
    )

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'skills'

    def save(self, *args, **kwargs):
        if self.workspace_id is None and self.project_id is not None:
            self.workspace_id = self.project.workspace_id
        super().save(*args, **kwargs)

    def __str__(self):
        return f'Skill {self.pk} {self.name!r}'


def skills_for(project):
    """The skills a workflow node in `project` may use: its workspace's (and, for a project
    that predates workspaces, its own)."""
    if project.workspace_id is None:
        return Skill.objects.filter(project=project)
    return Skill.objects.filter(this_computer.scope_q(), workspace_id=project.workspace_id)
