"""The workspace's issue tracker, as a workflow and an agent see it (`devtools.tracker_agents`).

The deliberate exception to "v1 never produces ACT" (`base.Tier`): creating an issue and
commenting on one are REVERSIBLE (an issue is closed or a comment deleted in the tracker by a
person), Varic-attributed (every issue it creates ends "Created by Varic"), and the workspace
turns them off in one place (`Workspace.agents_create_issues`). Nothing else a tracker can do —
search, a status change — is a capability here or anywhere (`integrations.tracker`).
"""

from .base import Action, BlastRadius, IntegrationManifest, Tier
from .registry import REGISTRY

MANIFEST = IntegrationManifest(
    id='tracker',
    name='Ticket tracker',
    actions=(
        Action(
            id='create_issue',
            label='Create a ticket',
            blast_radius=BlastRadius.REVERSIBLE,
            tier=Tier.ACT,
        ),
        Action(
            id='comment_issue',
            label='Comment on a ticket',
            blast_radius=BlastRadius.REVERSIBLE,
            tier=Tier.ACT,
        ),
    ),
)

REGISTRY.register(MANIFEST)
