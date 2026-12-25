"""Agent Builder subsystem — data model.

The generic workflow graph (definition, run, node run, callback) and its config
layer (Connection, Skill). The classes live in LEAF siblings — `models_workflow`,
`models_config` and `models_access` — and this module re-exports every one of them, so `from .models
import WorkflowRun` and Django's own `agentbuilder.models` app import keep working.

**A model's identity is NOT its module.** Django takes `app_label` from the app
config that CONTAINS the module (`agentbuilder.models_workflow` is inside the
`agentbuilder` app just as `agentbuilder.models` was), and `db_table` from
`app_label` + model name. So every table name, every FK, every `related_name` and
every migration is untouched by this split, and `makemigrations --check --dry-run`
stays clean — verified, not assumed.
"""

from core.models import (
    TimestampedModel,  # noqa: F401  (re-exported: the base every model here extends)
)

from .models_access import ConnectionGrant  # noqa: F401  (re-exported: who may use a connection)
from .models_config import (  # noqa: F401  (re-exported: the config layer)
    Connection,
    McpOAuthClient,
    Skill,
    skills_for,
)
from .models_workflow import (  # noqa: F401  (re-exported: the graph lifecycle)
    NodeRun,
    WorkflowDefinition,
    WorkflowRun,
)
