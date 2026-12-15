"""Integration contract (M1).

The one idea that keeps the Agent Builder generic: each integration *declares*
its own triggers, sources, and actions. The builder UI and run engine contain
zero per-integration knowledge — they read the registry and render/validate
whatever connectors declared. Adding a new system = one manifest + its read/write
code, with no change to the builder, pickers, run engine, or permission model.

These are plain frozen dataclasses (no Django) so the contract stays portable and
cheap to test.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol, runtime_checkable


class Tier(str, Enum):  # noqa: UP042
    """Permission tier of a capability.

    READ    — a source the agent may read freely.
    PROPOSE — an action the agent may prepare and show a human, but not execute.
    ACT     — an action the agent may execute without a per-run gate. Phase 2: v1
              produces ACT for exactly one thing, deliberately — creating and commenting
              on an issue in the workspace's tracker (`integrations/tracker.py`), which
              the workspace can turn off. Nothing else is ACT.
    """

    READ = 'read'
    PROPOSE = 'propose'
    ACT = 'act'


class BlastRadius(str, Enum):  # noqa: UP042
    """Consequence of executing a specific action, surfaced to the approver."""

    READ_ONLY = 'read_only'
    REVERSIBLE = 'reversible'
    DESTRUCTIVE = 'destructive'


@dataclass(frozen=True)
class Trigger:
    """An event an integration can emit to wake an agent."""

    id: str
    label: str


@dataclass(frozen=True)
class Source:
    """A read-only capability an integration exposes for investigation."""

    id: str
    label: str
    tier: Tier = Tier.READ  # sources are always READ


@dataclass(frozen=True)
class Query:
    """A read capability that returns a COLLECTION (rows), not a single document.

    A Source answers "read this one thing" (the PR diff); a Query answers "find
    all the things" (stuck jobs, sampled rows, open alerts) — the input a
    for-each / loop node iterates. Like Source it is always READ tier; the split
    exists so the builder can offer queries specifically where a node needs a
    list to fan out over. Phase 2 (P3+ in the roadmap) consumes these.
    """

    id: str
    label: str
    tier: Tier = Tier.READ  # queries are always READ


@dataclass(frozen=True)
class Action:
    """A write capability an integration offers, tagged by blast radius.

    v1 invariant: actions are PROPOSE tier — the platform executes only after a
    human approves. The one exception is the tracker's create/comment (ACT, see `Tier`).
    """

    id: str
    label: str
    blast_radius: BlastRadius
    tier: Tier = Tier.PROPOSE


@dataclass(frozen=True)
class IntegrationManifest:
    """What one connector declares to the registry."""

    id: str
    name: str
    triggers: tuple[Trigger, ...] = ()
    sources: tuple[Source, ...] = ()
    queries: tuple[Query, ...] = ()
    actions: tuple[Action, ...] = ()

    def trigger(self, trigger_id: str) -> Trigger | None:
        return next((t for t in self.triggers if t.id == trigger_id), None)

    def source(self, source_id: str) -> Source | None:
        return next((s for s in self.sources if s.id == source_id), None)

    def query(self, query_id: str) -> Query | None:
        return next((q for q in self.queries if q.id == query_id), None)

    def action(self, action_id: str) -> Action | None:
        return next((a for a in self.actions if a.id == action_id), None)


@runtime_checkable
class ConnectorHandler(Protocol):
    """The runtime side of a connector — what actually talks to the external
    system. A manifest *declares* capabilities; a handler *executes* them, given
    a host-bound connection (creds stay on the host, never in the definition).

    The engine's read / query / action node types call exactly these three
    methods; a connector implements whichever capabilities it declares. Each
    takes the resolved params (post {{ ref }} binding) and the opaque connection
    handle the host supplies.
    """

    def read_source(self, source_id: str, params: Mapping[str, Any], connection: Any) -> Any:
        """Read one document/value (a Source). Returns the node's output."""
        ...

    def run_query(self, query_id: str, params: Mapping[str, Any], connection: Any) -> list:
        """Run a collection query (a Query). Returns a list of rows to fan out over."""
        ...

    def execute_action(self, action_id: str, params: Mapping[str, Any], connection: Any) -> Any:
        """Execute an approved write (an Action). Returns the action result."""
        ...
