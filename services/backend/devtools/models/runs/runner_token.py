import secrets

from django.db import models


def generate_runner_token():
    return secrets.token_hex(32)


class RunnerToken(models.Model):
    project = models.ForeignKey('Project', on_delete=models.CASCADE, related_name='runner_tokens')
    token = models.CharField(max_length=64, unique=True, default=generate_runner_token)
    # The only liveness signal a CUSTOMER-machine runner has. Stamped by RunnerTokenAuth on every authenticated call,
    # coarsened to 5 minutes; read by the extension accept path's runner_offline
    # warning. NULL = this token has never polled.
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['project'], name='one_runner_token_per_project'),
        ]

    def __str__(self):
        return f'{self.project.name} - {self.token[:8]}'
