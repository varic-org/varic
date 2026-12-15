"""Agent Builder integration layer.

Public surface for the manifest contract + the process-global REGISTRY. Importing
this package registers every installed connector (each connector module calls
REGISTRY.register at import). Add a new connector by creating its module and
importing it in the "self-registering connectors" block below.
"""

# --- self-registering connectors (import = register) -------------------------
from . import (
    database,  # noqa: E402,F401  registers 'database'
    github,  # noqa: E402,F401  registers 'github'
    scheduler,  # noqa: E402,F401  registers 'scheduler'
    tracker,  # noqa: E402,F401  registers 'tracker'
)
from .base import (
    Action,
    BlastRadius,
    ConnectorHandler,
    IntegrationManifest,
    Query,
    Source,
    Tier,
    Trigger,
)
from .registry import (
    REGISTRY,
    DuplicateIntegration,
    Registry,
    UnknownIntegration,
)

__all__ = [
    'Action',
    'BlastRadius',
    'ConnectorHandler',
    'IntegrationManifest',
    'Query',
    'Source',
    'Tier',
    'Trigger',
    'REGISTRY',
    'Registry',
    'DuplicateIntegration',
    'UnknownIntegration',
]
