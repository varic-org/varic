from django.db import models

from ... import this_computer
from ..model_secrets import ModelSecrets


class WorkspaceCredential(ModelSecrets):
    """The workspace's model keys: what every project in it, and work with no project at all,
    spends when the project holds no key of that provider (CONTRACT.md D3). A project's own key
    always wins; another project's never acts (`credresolve.model_keys`).

    Any active member manages them -- the keys serve everyone in the workspace, and a member
    who can run work can already spend them.

    One per workspace; on this computer, one per hosted workspace (`this_computer`): the
    just-me keys, sign-ins and model server Acme's work spends are never Beta's. `of` is the
    one way to the row."""

    workspace = models.ForeignKey('Workspace', on_delete=models.CASCADE, related_name='+')
    cloud_workspace_id = models.PositiveBigIntegerField(
        null=True, blank=True, db_index=True, default=this_computer.tag
    )
    #: On this computer, MY harness for this hosted workspace (just me): work here with no
    #: project harness runs on it while it can run, ahead of the team's default
    #: (`harness.resolve.workspace_default`). Never read on hosted, never sent to it.
    harness = models.ForeignKey(
        'DevToolsHarness', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )

    #: {provider: {ok, at, error}}: what its vendor last said of each key here
    #: (`credentials_core.vendor_keys.check`), as `ProjectCredential.provider_checks`.
    provider_checks = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['workspace'],
                condition=models.Q(cloud_workspace_id__isnull=True),
                name='one_credential_per_workspace',
            ),
            models.UniqueConstraint(
                fields=['workspace', 'cloud_workspace_id'],
                condition=models.Q(cloud_workspace_id__isnull=False),
                name='one_credential_per_cloud_workspace',
            ),
        ]

    @classmethod
    def of(cls, workspace, create=False):
        """The active workspace's row for `workspace` (made, with `create`), else None."""
        scope = {'workspace': workspace, 'cloud_workspace_id': this_computer.tag()}
        if create:
            return cls.objects.get_or_create(**scope)[0]
        return cls.objects.filter(**scope).first()

    def __str__(self):
        return f'Model keys for workspace {self.workspace_id}'
