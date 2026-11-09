"""credentials_core — which credential acts, decided once, for every plane.

One brain, two homes. The same precedence runs where no database is shared:

  services/backend/devtools/  — cloud host (Django ORM + Postgres, Fernet secret_config)
  services/orchestrator/      — local/desktop host (sqlite + the OS-keychain spawn seam)

Shared code rather than a mirror test, per docs/ARCHITECTURE.md §5's ranking — the existing
cross-plane credential mirror is ungated, so a second one would be a mirror nobody checks.

The seam's three roles (docs/EXTENDING.md): `spec.py` is the DEFINITION, a per-host store is
the PROVIDER (Step 2), and every read site becomes a CONSUMER that reaches a secret only
through `resolve` (Step 4). Rows cross this boundary as `ConnectionView`s — never a Django
model, never a sqlite3.Row.

Import contexts that must all keep working, same four as the other shared cores:
  1. repo dev/tests:   cwd=services/ or PYTHONPATH=services
  2. backend Django:   settings.py appends services/ to sys.path
  3. backend Docker:   images build from the repo root and COPY this dir to /app/credentials_core
  4. packaged desktop: electron-builder extraResources -> Resources/py/credentials_core
"""

from .conflict import conflict_pair, survivor_public_config
from .provenance import (
    ADDRESS_KEYS,
    ADOPTED_FROM,
    ADOPTED_ON,
    CONFLICT,
    CONFLICT_WINNER_ID,
    FROM_MACHINE_STORE,
    FROM_OS_KEYCHAIN,
    FROM_PROJECT_CREDENTIAL,
    GRANT_CONNECT_ID,
    GRANT_EXPIRED,
    INTEGRATION_KEYS,
    PUBLIC_CONFIG_KEYS,
    REPO,
    TOKEN_SCOPES,
    VALIDATED_AT,
    VALIDATION_ERROR,
    WAS_EFFECTIVE,
    acting_row_id,
    kept_keys,
    preference_key,
    recorded_winner_ids,
)
from .registry import (
    ANTHROPIC,
    ANTHROPIC_API_KEY,
    ANTHROPIC_SUBSCRIPTION,
    API_KEY,
    CLOUD,
    ENDPOINT,
    ENDPOINT_SERVER_CLOUD,
    ENDPOINT_SERVER_LOCAL,
    GITHUB,
    GITHUB_PAT,
    INTEGRATIONS,
    LOCAL,
    REGISTRY,
    SHARED_IDENTITY_INTEGRATIONS,
    SUBSCRIPTION,
    CredentialKind,
    kind_for,
    row_for,
)
from .resolve import ACCOUNT, BOT, OWN_ONLY, POST_REVIEW, resolve
from .spec import ConnectionView, CredentialStore, Resolved
from .state import (
    EXPIRED,
    INVALID,
    STORED,
    UNCHECKED,
    USABLE,
    VALID,
    record_state,
    row_state,
    usable,
)
from .validate import NO_SECRET, Verdict, checkable, not_reached, stamps, unasked, validate

__all__ = [
    'ACCOUNT',
    'ADOPTED_FROM',
    'ADOPTED_ON',
    'ANTHROPIC',
    'ANTHROPIC_API_KEY',
    'ANTHROPIC_SUBSCRIPTION',
    'API_KEY',
    'BOT',
    'CLOUD',
    'CONFLICT',
    'CONFLICT_WINNER_ID',
    'ENDPOINT',
    'ENDPOINT_SERVER_CLOUD',
    'ENDPOINT_SERVER_LOCAL',
    'FROM_MACHINE_STORE',
    'FROM_OS_KEYCHAIN',
    'FROM_PROJECT_CREDENTIAL',
    'GITHUB',
    'GITHUB_PAT',
    'GRANT_CONNECT_ID',
    'INTEGRATIONS',
    'EXPIRED',
    'GRANT_EXPIRED',
    'INTEGRATION_KEYS',
    'INVALID',
    'LOCAL',
    'NO_SECRET',
    'OWN_ONLY',
    'POST_REVIEW',
    'ADDRESS_KEYS',
    'PUBLIC_CONFIG_KEYS',
    'REGISTRY',
    'REPO',
    'SHARED_IDENTITY_INTEGRATIONS',
    'STORED',
    'SUBSCRIPTION',
    'TOKEN_SCOPES',
    'UNCHECKED',
    'USABLE',
    'VALID',
    'VALIDATED_AT',
    'VALIDATION_ERROR',
    'WAS_EFFECTIVE',
    'ConnectionView',
    'CredentialKind',
    'CredentialStore',
    'Resolved',
    'Verdict',
    'acting_row_id',
    'checkable',
    'conflict_pair',
    'kind_for',
    'not_reached',
    'preference_key',
    'kept_keys',
    'record_state',
    'recorded_winner_ids',
    'resolve',
    'row_for',
    'row_state',
    'stamps',
    'survivor_public_config',
    'unasked',
    'usable',
    'validate',
]
