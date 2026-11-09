"""Encryption layer for per-project credentials (see MULTI_TENANT_CREDENTIALS_PLAN.md).

Secrets (GitHub token, Anthropic key) are encrypted at rest with Fernet, using
``MultiFernet`` from day one so keys can be rotated without a data migration:
the primary (first) key encrypts, any key in the list decrypts. Key material lives
in ``settings.CREDENTIAL_ENCRYPTION_KEY`` — a comma-separated list of Fernet keys,
SEPARATE from ``SECRET_KEY``.

This is deliberately NOT the plaintext ``RunnerToken`` pattern: those are internal
platform tokens; these are bearer credentials to the user's external GitHub/Anthropic
accounts and must never be stored or logged in the clear.
"""

from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings


class CredentialEncryptionError(RuntimeError):
    """Raised when the encryption key is missing or malformed."""


def _multifernet() -> MultiFernet:
    """Build a MultiFernet from the configured comma-separated key list.

    Fails fast with a clear, actionable error if the key is unset — the feature
    only calls this when a secret is actually being encrypted/decrypted, so an
    unconfigured deployment that never touches credentials is unaffected.
    """
    raw = (settings.CREDENTIAL_ENCRYPTION_KEY or '').strip()
    keys = [k.strip() for k in raw.split(',') if k.strip()]
    if not keys:
        raise CredentialEncryptionError(
            'CREDENTIAL_ENCRYPTION_KEY is not set. Generate one with: '
            'python -c "from cryptography.fernet import Fernet; '
            'print(Fernet.generate_key().decode())" '
            'then set it (comma-separated, primary key first), separate from DJANGO_SECRET_KEY.'
        )
    try:
        return MultiFernet([Fernet(k.encode()) for k in keys])
    except Exception as exc:  # malformed key material
        raise CredentialEncryptionError(f'Invalid CREDENTIAL_ENCRYPTION_KEY: {exc}') from exc


def encrypt(plaintext: str) -> bytes:
    """Encrypt a secret with the primary key. Returns the Fernet token as bytes."""
    return _multifernet().encrypt(plaintext.encode())


def decrypt(token) -> str:
    """Decrypt a Fernet token (bytes / memoryview from a BinaryField) to plaintext."""
    return _multifernet().decrypt(bytes(token)).decode()


def rotate(token) -> bytes:
    """Re-encrypt a token with the current primary key (used by rotate_credential_key)."""
    return _multifernet().rotate(bytes(token))
