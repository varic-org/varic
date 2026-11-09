"""Integration registry (M1).

A process-global catalog of installed connector manifests. Connectors register
themselves at import time; the builder reads the registry to populate its node
pickers, and the run engine reads it to resolve an action's blast radius before
creating a Proposal.

Aggregation helpers (`offered_triggers/sources/actions`) flatten every installed
connector's declarations into picker-ready rows, each annotated with the owning
integration — so the Trigger/Source/Action pickers are generated, never hardcoded.
"""

from __future__ import annotations

from .base import Action, IntegrationManifest, Query


class DuplicateIntegration(ValueError):
    pass


class UnknownIntegration(KeyError):
    pass


class Registry:
    def __init__(self) -> None:
        self._by_id: dict[str, IntegrationManifest] = {}

    # ---- registration -------------------------------------------------------
    def register(self, manifest: IntegrationManifest) -> IntegrationManifest:
        if manifest.id in self._by_id:
            raise DuplicateIntegration(f'integration {manifest.id!r} already registered')
        self._by_id[manifest.id] = manifest
        return manifest

    def clear(self) -> None:
        """Test hook — reset the registry. Not used in production."""
        self._by_id.clear()

    # ---- lookup -------------------------------------------------------------
    def all(self) -> list[IntegrationManifest]:
        return list(self._by_id.values())

    def get(self, integration_id: str) -> IntegrationManifest:
        try:
            return self._by_id[integration_id]
        except KeyError:
            raise UnknownIntegration(integration_id) from None

    def resolve_query(self, integration_id: str, query_id: str) -> Query:
        """Look up a declared collection query — used by the run engine before a
        for-each / loop node fans out over its rows. Raises if either the
        integration or the query is not installed/declared."""
        query = self.get(integration_id).query(query_id)
        if query is None:
            raise UnknownIntegration(f'{integration_id}:{query_id}')
        return query

    def resolve_action(self, integration_id: str, action_id: str) -> Action:
        """Look up a declared action — used by the run engine to stamp a
        Proposal with the right tier + blast radius. Raises if either the
        integration or the action is not installed/declared."""
        action = self.get(integration_id).action(action_id)
        if action is None:
            raise UnknownIntegration(f'{integration_id}:{action_id}')
        return action

    # ---- aggregation for the builder pickers --------------------------------
    def offered_triggers(self) -> list[dict]:
        return [self._row(m, t.id, t.label) for m in self.all() for t in m.triggers]

    def offered_sources(self) -> list[dict]:
        return [
            {**self._row(m, s.id, s.label), 'tier': s.tier.value}
            for m in self.all()
            for s in m.sources
        ]

    def offered_queries(self) -> list[dict]:
        return [
            {**self._row(m, q.id, q.label), 'tier': q.tier.value}
            for m in self.all()
            for q in m.queries
        ]

    def offered_actions(self) -> list[dict]:
        return [
            {
                **self._row(m, a.id, a.label),
                'tier': a.tier.value,
                'blast_radius': a.blast_radius.value,
            }
            for m in self.all()
            for a in m.actions
        ]

    @staticmethod
    def _row(manifest: IntegrationManifest, item_id: str, label: str) -> dict:
        return {
            'integration': manifest.id,
            'integration_name': manifest.name,
            'id': item_id,
            'label': label,
        }


# Process-global registry. Connectors register into this at import time (see
# agentbuilder/integrations/__init__.py and apps.AgentbuilderConfig.ready).
REGISTRY = Registry()
