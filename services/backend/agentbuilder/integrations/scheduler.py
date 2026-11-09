"""Built-in `scheduler` connector (M1).

Provides the trigger-only capabilities every project has for free: a cron
schedule and a manual "run now". No sources, no actions. This is the first real
manifest in the registry and gives the Trigger picker content before any external
connector (GitHub, M2) is installed.
"""

from .base import IntegrationManifest, Trigger
from .registry import REGISTRY

MANIFEST = IntegrationManifest(
    id='scheduler',
    name='Scheduler',
    triggers=(
        Trigger(id='cron', label='On a schedule (cron)'),
        Trigger(id='manual', label='Manual / run now'),
    ),
)

REGISTRY.register(MANIFEST)
