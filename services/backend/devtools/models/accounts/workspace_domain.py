from django.db import models

from core.models import TimestampedModel


class WorkspaceDomain(TimestampedModel):
    """An email domain a workspace claims, and whether that claim was proved.

    The claim alone grants nothing. Surfacing "your team at acme.com is already on
    varic" to a stranger is an access decision, and basing it on a string an admin
    typed would let anyone learn which of our customers exist by signing up with a
    guessed address. Discovery reads `verified`, never the raw domain.
    """

    class Method(models.TextChoices):
        DNS_TXT = 'dns_txt', 'DNS TXT record'

    workspace = models.ForeignKey('Workspace', on_delete=models.CASCADE, related_name='domains')
    domain = models.CharField(max_length=255, db_index=True)
    verified = models.BooleanField(default=False)
    verification_token = models.CharField(max_length=64, blank=True)
    verification_method = models.CharField(
        max_length=12,
        choices=Method.choices,
        default=Method.DNS_TXT,
    )
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['domain']
        constraints = [
            models.UniqueConstraint(fields=['workspace', 'domain'], name='unique_workspace_domain'),
        ]

    def __str__(self):
        return f'{self.domain} ({"verified" if self.verified else "unverified"})'
