from django.db import models

from core.models import TimestampedModel


class EmailVerification(TimestampedModel):
    """Proof that a signup actually controls the address it claimed.

    Load-bearing, not hygiene: domain discovery shows a stranger which workspaces
    exist at a company, and the only thing standing between that and a customer-list
    leak is that the address was proved. An unverified account can sign in but can
    neither see domain suggestions nor request to join by domain.
    """

    user = models.OneToOneField(
        'auth.User',
        on_delete=models.CASCADE,
        related_name='email_verification',
    )
    email = models.EmailField()
    code = models.CharField(max_length=12)
    token = models.CharField(max_length=64, unique=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-created_at']

    @property
    def is_verified(self) -> bool:
        return self.verified_at is not None

    def __str__(self):
        return f'{self.email} ({"verified" if self.is_verified else "pending"})'
