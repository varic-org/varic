"""The chat apps an agent is reached through (Slack today). The ONLY place a channel id maps to
code: generic agent code asks the row for the turn or event in hand and never names a channel.

A row comes from its provider module's `CHANNEL`. Optional behaviour is an absent capability,
never a stub that raises: `can()` answers False for anything a row does not declare."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cache


@dataclass(frozen=True)
class Notes:
    """What a channel adds to a box turn: the system note, the line before the prompt, its
    Varic tool groups, and how to treat what it brings in."""

    note: str = ''
    lead: str = ''
    groups: tuple[str, ...] = ()
    untrusted: str = ''


@dataclass(frozen=True)
class ChatChannel:
    id: str  # == AgentEvent.Source value == its Connection.integration
    name: str  # how people call it: "Slack"
    trigger_kinds: tuple[str, ...]  # the trigger kinds that listen in one of its channels
    bind: Callable  # (Connection, workspace, stored secrets) -> None: stamp the tenant its token names
    owns: Callable  # (thread dict) -> bool: a thread of this channel
    say: Callable  # (Agent, thread, text) -> None: a line in that thread, from Varic
    resolve: Callable  # (AgentEvent) -> agents_inbox.Addressed, or raises agents_inbox.Drop
    thread: Callable  # (AgentTurn) -> the thread the turn talks in here, {} when none
    reply: Callable  # (AgentTurn) -> None: a finished turn's answer, in its thread
    waiting: Callable  # (AgentTurn, card) -> None: the run waits on an approval
    notes: Callable  # (AgentTurn, *, quiet, fresh) -> Notes
    files_in: Callable  # (AgentTurn) -> [{name, data} | {name, error}]
    tool: Callable  # (AgentTurn, name, args) -> str | dict, for names with `tool_prefix`
    tool_prefix: str
    capabilities: frozenset

    def can(self, capability: str) -> bool:
        return capability in self.capabilities


@cache
def registry() -> dict[str, ChatChannel]:
    """Late import: provider modules import this one."""
    from . import agents_slack_channel

    return {c.id: c for c in (agents_slack_channel.CHANNEL,)}


def can(channel_id: str, capability: str) -> bool:
    row = registry().get(channel_id)
    return row is not None and row.can(capability)


def bind(conn, workspace, before: dict) -> None:
    """A chat connection being saved takes the tenant its token names; `before`: its old secrets."""
    if row := registry().get(conn.integration):
        row.bind(conn, workspace, before)


def for_event(event) -> ChatChannel | None:
    return registry().get(event.source)


def for_trigger(kind: str) -> ChatChannel | None:
    return next((c for c in registry().values() if kind in c.trigger_kinds), None)


def for_thread(thread: dict) -> ChatChannel | None:
    return next((c for c in registry().values() if c.owns(thread)), None)


def thread_of(turn) -> dict:
    return next((t for c in registry().values() if (t := c.thread(turn))), {})


def for_turn(turn) -> ChatChannel | None:
    """The channel a turn talks in: its own thread's, or the thread its chat began in."""
    return next((c for c in registry().values() if c.thread(turn)), None)
