"""A GitHub grant: one App installation + the user token it minted.

USER-SCOPED, NOT PROJECT-SCOPED, and that is the entire reason this model exists
rather than another `agentbuilder.Connection` row. The create-project wizard offers
"Connect GitHub" *before* a project exists, and `Connection.project` is non-nullable —
so the grant cannot live there. Repo choice stays per project.

**MANY PER PERSON, NOT ONE (D2, answered 2026-09-09).** This was a `OneToOneField` when
the plan still assumed connect-once-reuse-everywhere. D2 was answered the other way:
each project has its own connect, even for the same repository on the same account, and
a user may want to connect a second GitHub account entirely. The second half of that is
what changes the table — a person may hold a work account and a personal
one, and a one-to-one row makes the second permanently unreachable. So a user has as many
rows as they have authorized GitHub accounts, and every surface names WHICH one it means.

The token is a bearer credential to the user's own GitHub account, so it follows
`Connection.secret_config` exactly: Fernet at rest via `devtools.crypto`, decrypted on
access, never cached in the clear on the instance.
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
    #: The browser round trip that produced this grant — a uuid minted by
    #: `github/oauth/start/`, signed into the OAuth `state`, and stamped back on here by the
    #: callback.
    #:
    #: IT EXISTS FOR THE CREATE WIZARD, which has no project. Every other surface names the
    #: grant it means by the project spending it; the wizard cannot, because the project does
    #: not exist until Create. So the wizard holds this id in its own state and asks for
    #: "the grant MY consent screen just produced" — never "whatever account this user has",
    #: which is the implicit resolution D2 was answered against.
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
