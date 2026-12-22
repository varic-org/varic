"""A GitHub App grant: the installation and the user token one Connect GitHub minted.

User-scoped: a person may hold one per GitHub account. The workspace's GitHub connection
(`agentbuilder.Connection`) holds a copy of the token once an admin uses the grant there;
`connect_id` names the round trip that produced it. The token is Fernet-encrypted at rest.
"""

from django.db import models

from core.models import TimestampedModel
from devtools.crypto import decrypt, encrypt


class GitHubAccount(TimestampedModel):
    """A user's GitHub App installation and the user access token it minted.

    PENDING is a first-class state, not an error: a non-admin installing on an
    organisation gets `setup_action=request` — GitHub creates no installation and
    mints no token until an org admin approves. That must read as *waiting*, never as
    connected, or the wizard promises a grant the runner does not have (plan §8 R-1).
    """

    class Status(models.TextChoices):
        CONNECTED = 'connected', 'Connected'
        PENDING = 'pending', 'Pending approval'
        REVOKED = 'revoked', 'Revoked'

    user = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='github_accounts')
    # Absent while PENDING: an org install awaiting approval has no installation yet.
    installation_id = models.BigIntegerField(null=True, blank=True)
    account_login = models.CharField(max_length=255, blank=True)
    account_type = models.CharField(max_length=20, blank=True)  # 'User' | 'Organization'
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    token_enc = models.BinaryField(null=True, blank=True)
    #: The Connect GitHub round trip that produced this grant (`github/oauth/start/`).
    connect_id = models.CharField(max_length=64, blank=True, db_index=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            # ONE ROW PER (USER, GITHUB ACCOUNT). The identity is the GitHub account, so
            # `account_login` is the key and `installation_id` is not:
            #
            #  - `installation_id` is NULL for every PENDING row and for a bare re-auth (the
            #    `incomplete` state exists precisely because it can be missing), and NULLs do
            #    not collide in a unique index — so it would constrain nothing in exactly the
            #    states that duplicate.
            #  - It identifies an INSTALLATION, not an account. Reinstalling the App on the
            #    same account mints a new id, which would leave two rows for one GitHub
            #    account — the opposite of the invariant wanted here.
            #  - `account_login` is also what the surfaces render and what "other github
            #    account" means to a reader.
            #
            # The blank login is included rather than excluded, so a user has at most ONE
            # unnamed grant: a `setup_action=request` names nobody and a failed `/user`
            # lookup leaves us nothing to name, and letting those pile up would be an
            # unbounded row of anonymous grants nobody can tell apart on screen. A GitHub
            # rename creates a second row (the numerically stable `/user` id would not) —
            # visible, disconnectable, and not worth a new column here.
            models.UniqueConstraint(
                fields=['user', 'account_login'], name='uniq_github_account_per_user'
            ),
        ]

    # --- decrypt-on-access: never cache plaintext on the instance ---
    @property
    def token(self) -> str:
        if not self.token_enc:
            return ''
        try:
            return decrypt(bytes(self.token_enc))
        except Exception:
            return ''

    @token.setter
    def token(self, value):
        self.token_enc = encrypt(value) if value else None

    def __str__(self):
        return f'GitHubAccount {self.pk} {self.account_login or "?"} ({self.status})'
