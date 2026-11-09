from datetime import timedelta

from django.db import models
from django.utils import timezone

from core.models import TimestampedModel

INSTALL_TOKEN_TTL = timedelta(hours=24)


def _default_expiry():
    return timezone.now() + INSTALL_TOKEN_TTL


class BoxInstallToken(TimestampedModel):
    """The single-use secret inside an install command. It buys exactly one enroll.

    The box's long-lived token is minted AT ENROLL and handed only to the server, so the one
    secret an admin ever copies is short-lived and dead after its first use -- pasting the
    command into a chat or a ticket leaks nothing a day later. Compared as sha256; the clear
    command is also kept sealed (`sealed`) while it is live, so every tab shows the same one.
    """

    workspace = models.ForeignKey(
        'Workspace', on_delete=models.CASCADE, related_name='box_install_tokens'
    )
    host = models.ForeignKey('WorkerHost', on_delete=models.CASCADE, related_name='install_tokens')
    token_hash = models.CharField(max_length=64, unique=True)
    prefix = models.CharField(max_length=12)
    expires_at = models.DateTimeField(default=_default_expiry)
    used_at = models.DateTimeField(null=True, blank=True)
    #: "Get a new command" was pressed after this one: it no longer enrolls, and a server
    #: running it is told a newer command replaced it rather than that varic never issued it.
    replaced_at = models.DateTimeField(null=True, blank=True)
    #: The command itself, sealed (`crypto.encrypt`), so every tab and every mount shows the
    #: SAME live command instead of minting one that voids the copy already pasted. Cleared
    #: once it is spent or replaced: a dead command has nothing to show.
    sealed = models.BinaryField(null=True, blank=True)
    created_by = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.prefix}… → {self.host_id}'
