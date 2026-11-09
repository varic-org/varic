import hashlib
import secrets
from datetime import timedelta

from django.db import models
from django.utils import timezone

from core.models import TimestampedModel

# 90 days. A runner token is a server-side secret on a box we operate and lives
# forever; this one sits in chrome.storage on a laptop that travels, gets resold and
# gets stolen, and its holder can spend money with it. A finite life is the only
# control that keeps working after the laptop stops being ours to reason about.
TOKEN_TTL = timedelta(days=90)
# NO CAP. Removed outright after it refused an ordinary sign-in mid-test — no cap on
# extension tokens, none on builds.
#
# What it was: ten live tokens per user, enforced at mint with a 409. What it was FOR: the
# token sits in chrome.storage on a laptop that travels, gets resold and gets stolen, and its
# holder can spend money with it — the cap bounded how many such credentials one account could
# accumulate. What made it bite: the extension holds its token in `chrome.storage.session`, so
# every browser restart signs the designer out and their next sign-in mints another token that
# nothing revoked. The churn is the defect; the cap was only where it surfaced.
#
# `None` means unlimited. The name survives so the mint route reads the policy from one place
# rather than having the rule deleted out of it.
MAX_ACTIVE_PER_USER = None

# THE BOUND THAT REPLACED THE CAP. A token untouched for this long is not live.
#
# The churn the cap was blamed for is real and structural: the extension holds its token in
# `chrome.storage.session` (memory-only, cleared when the browser closes —
# apps/extension/src/background/auth.ts), so a token's REAL life is one browser session while
# TOKEN_TTL kept it valid for a quarter. Every restart minted another, nothing retired the
# last, and the live-credential count only ever grew: a dev database reached 59, each one a
# working credential that can spend money.
#
# WHY IDLE AND NOT A CAP. A cap refuses the sign-in in front of you to punish the sixty behind
# it (R202: "no cap stops a designer mid-flight"), and superseding at mint would invalidate the
# browser next to this one. Idling refuses nothing and revokes nothing — it only stops counting
# as live the tokens whose browser has demonstrably gone. That is what `last_used_at` was put on
# this model for; until now nothing read it.
#
# WHY 14 DAYS. Long enough that a holiday plus a slow week cannot sign anyone out, short enough
# that the working set is "browsers used this fortnight" rather than "every browser this quarter".
# Being wrong costs one click: the panel's Build is enabled on mark COUNT and starts a sign-in
# when the token is gone (apps/extension/src/panel/panel.ts), so the marks survive an expiry.
IDLE_TTL = timedelta(days=14)


def _default_expiry():
    return timezone.now() + TOKEN_TTL


def hash_token(plaintext: str) -> str:
    """Bare SHA-256, no salt and no KDF, deliberately.

    A salt would make the lookup impossible (we have only the presented string, and
    scanning every row to find the match is the thing an index exists to prevent), and a
    KDF defends against guessing a LOW-entropy secret. This secret is 256 bits from
    `secrets.token_urlsafe` — there is nothing to guess. What the hash buys is that a
    database dump, a log line or a backup does not hand anyone a working credential,
    which is the actual threat here.
    """
    return hashlib.sha256(plaintext.encode()).hexdigest()


def generate_extension_token() -> str:
    return secrets.token_urlsafe(32)


class ExtensionToken(TimestampedModel):
    """A browser-held bearer credential, scoped to a USER (memo §2.1).

    NOT modelled on RunnerToken's storage. RunnerToken is plaintext, unrotatable and
    unexpiring, and that is defensible for a secret we generate onto a machine we
    operate, distributed by our own converger. This one is copied into a browser
    extension on a customer's laptop, so it gets the three things that token lacks and
    the reason each is here is written down rather than inherited by default:

      * `token_hash` instead of the plaintext — see hash_token above.
      * `revoked_at` — the designer whose laptop was stolen needs a kill switch that is
        not "delete the row and hope nothing else pointed at it"; keeping the row keeps
        the audit trail of what that credential did.
      * `expires_at` — an abandoned install stops being a live credential on its own.
        Without it, every token ever minted is valid forever and the only bound on the
        live-credential count is how many people ever tried the product.
      * `last_used_at` — the input to "is this token still in use", which is what makes
        expiry safe to enforce rather than a support ticket generator. It is what IDLE_TTL
        reads: an absolute TTL alone bounds the count by how long people have been
        customers, which is not a bound at all.

    NO one-per-user unique constraint, unlike RunnerToken's one-per-project. The design
    is one token per browser PROFILE (work Chrome, personal Chrome, a second laptop) and
    the profile is not something the server can identify — `label` is cosmetic text the
    client supplies, so making it an identity would either fail a legitimate re-mint or
    silently revoke a credential another profile is still using. The bound is IDLE_TTL,
    applied at READ time, which retires the thing we actually care about (live credentials)
    without pretending to know which browser is which and without refusing anyone a sign-in.
    """

    user = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='extension_tokens')
    token_hash = models.CharField(max_length=64, unique=True)
    # First 8 chars of the plaintext, so a revoke UI can say WHICH token it is about.
    # 8 chars of a 256-bit secret is not enough to attack and is the only part of it
    # that ever exists on the server again after the mint response.
    token_prefix = models.CharField(max_length=12, default='', blank=True)
    # Client-supplied, cosmetic ("Work Chrome"). Never an identity — see class docstring.
    label = models.CharField(max_length=100, default='', blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(default=_default_expiry)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'ExtensionToken({self.user_id}: {self.token_prefix}…)'

    def is_live(self, now=None) -> bool:
        now = now or timezone.now()
        if self.revoked_at is not None or self.expires_at <= now:
            return False
        # `created_at` for a token that has never been presented: the connect page hands it to
        # the extension and nothing calls the API until the designer presses Build, so idling
        # from `last_used_at` alone would 401 every token the second after it was minted.
        return (self.last_used_at or self.created_at) > now - IDLE_TTL

    @classmethod
    def live_q(cls, now=None) -> models.Q:
        """The queryset spelling of is_live, so there is exactly ONE definition of live.

        Two that drift apart is a listing offering a designer a token to revoke that already
        401s, or hiding a working one from the person trying to kill it after a theft.
        """
        now = now or timezone.now()
        idle_since = now - IDLE_TTL
        return models.Q(revoked_at__isnull=True, expires_at__gt=now) & (
            models.Q(last_used_at__gt=idle_since)
            | models.Q(last_used_at__isnull=True, created_at__gt=idle_since)
        )

    @classmethod
    def mint(cls, user, label: str = '') -> tuple['ExtensionToken', str]:
        """Create a token and return (row, plaintext). The plaintext exists here and in
        the mint response and nowhere else, ever."""
        plaintext = generate_extension_token()
        row = cls.objects.create(
            user=user,
            token_hash=hash_token(plaintext),
            token_prefix=plaintext[:8],
            label=label[:100],
        )
        return row, plaintext
