"""The chat apps an agent is reached through (Slack, Microsoft Teams). The ONLY place a channel id maps to
code: generic agent code asks the row for the turn or event in hand and never names a channel.

A row comes from its provider module's `CHANNEL`. Optional behaviour is an absent capability,
never a stub that raises: `can()` answers False for anything a row does not declare."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

from django.db.models import Q

ANY = '*'  # a trigger's channel: every channel the bot is in, in any chat app


def hears(trigger, app: str) -> bool:
    """Whether chat app `app` hears `trigger`: any app, unless the trigger names one (`config.app`)."""
    return trigger.config.get('app', '') in ('', app)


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
    names_channel: Callable  # (channel id) -> bool: an id of one of its channels
    bind: Callable  # (Connection, workspace, stored secrets) -> None: stamp the tenant its token names
    connection: Callable  # (project, workspace) -> its usable Connection there, or None
    owns: Callable  # (thread dict) -> bool: a thread of this channel
    say: Callable  # (Agent, thread, text) -> None: a line in that thread, from Varic
    resolve: Callable  # (AgentEvent) -> agents_inbox.Addressed, or raises agents_inbox.Drop
    thread: Callable  # (AgentTurn) -> the thread the turn talks in here, {} when none
    reply: Callable  # (AgentTurn) -> None: a finished turn's answer, in its thread
    waiting: Callable  # (AgentTurn, card) -> None: the run waits on an approval
    notes: Callable  # (AgentTurn, *, quiet, fresh) -> Notes
    joined: Callable  # (Connection) -> {id: name}: the channels it can post in
    files_in: Callable  # (AgentTurn) -> [{name, data} | {name, error}]
    capabilities: frozenset
    tool: Callable | None = None  # (AgentTurn, name, args) -> str | dict, names with tool_prefix
    tool_prefix: str = ''  # its agent tools' names start with this; '' when it has none

    def can(self, capability: str) -> bool:
        return capability in self.capabilities


@cache
def registry() -> dict[str, ChatChannel]:
    """Late import: provider modules import this one."""
    from . import agents_slack_channel, agents_teams_channel

    return {c.id: c for c in (agents_slack_channel.CHANNEL, agents_teams_channel.CHANNEL)}


def can(channel_id: str, capability: str) -> bool:
    row = registry().get(channel_id)
    return row is not None and row.can(capability)


def bind(conn, workspace, before: dict) -> None:
    """A chat connection being saved takes the tenant its token names; `before`: its old secrets."""
    if row := registry().get(conn.integration):
        row.bind(conn, workspace, before)


def for_event(event) -> ChatChannel | None:
    return registry().get(event.source)


def for_trigger(kind: str, config: dict | None = None) -> ChatChannel | None:
    """The chat app a trigger listens in: the one its channel id belongs to, else the first that
    has the kind (its channel is ANY, or not picked yet)."""
    rows = [c for c in registry().values() if kind in c.trigger_kinds]
    if named := [c for c in rows if c.id == (config or {}).get('app')]:
        return named[0]
    channel = str((config or {}).get('channel_id') or '')
    return next(
        (c for c in rows if channel and c.names_channel(channel)), rows[0] if rows else None
    )


def names() -> str:
    """Every chat app, as people call them: "Slack or Teams"."""
    return ' or '.join(c.name for c in registry().values())


def names_for(kind: str) -> str:
    """The chat apps a trigger kind can listen in, as people call them: "Slack or Teams"."""
    return ' or '.join(c.name for c in registry().values() if kind in c.trigger_kinds)


def agents_of(conn, prefix='agent__') -> Q:
    """The agents a chat connection answers for: its workspace's live projects' and the
    workspace's agents with no project."""
    ws = conn.workspace_id
    return Q(
        **{f'{prefix}project__workspace_id': ws, f'{prefix}project__deleted_at__isnull': True}
    ) | Q(**{f'{prefix}project__isnull': True, f'{prefix}workspace_id': ws})


def for_thread(thread: dict) -> ChatChannel | None:
    return next((c for c in registry().values() if c.owns(thread)), None)


def thread_of(turn) -> dict:
    return next((t for c in registry().values() if (t := c.thread(turn))), {})


def for_turn(turn) -> ChatChannel | None:
    """The channel a turn talks in: its own thread's, or the thread its chat began in."""
    return next((c for c in registry().values() if c.thread(turn)), None)
