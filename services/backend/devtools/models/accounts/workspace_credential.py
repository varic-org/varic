from django.db import models

from ..model_secrets import ModelSecrets


class WorkspaceCredential(ModelSecrets):
    """The workspace's model keys: what every project in it, and work with no project at all,
    spends when the project holds no key of that provider (CONTRACT.md D3). A project's own key
    always wins; another project's never acts (`credresolve.model_keys`).

    Any active member manages them -- the keys serve everyone in the workspace, and a member
    who can run work can already spend them.

    One per workspace; `of` is the one way to the row."""

    workspace = models.ForeignKey('Workspace', on_delete=models.CASCADE, related_name='+')
    #: {provider: {ok, at, error}}: what its vendor last said of each key here
    #: (`credentials_core.vendor_keys.check`), as `ProjectCredential.provider_checks`.
    provider_checks = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['workspace'], name='one_credential_per_workspace'),
        ]

    @classmethod
    def of(cls, workspace, create=False):
        """The row for `workspace` (made, with `create`), else None."""
        if create:
            return cls.objects.get_or_create(workspace=workspace)[0]
        return cls.objects.filter(workspace=workspace).first()

    def __str__(self):
        return f'Model keys for workspace {self.workspace_id}'
