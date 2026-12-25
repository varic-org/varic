from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Literal

from ..triggers import TIME

#: `chat`: Slack or Teams, either one; `slack`/`teams`: that app only.
Need = Literal['provider', 'chat', 'slack', 'teams', 'github']
#: Input kinds that take a channel of a chat app: `{'id', 'name'}`.
CHANNELS = frozenset({'slack_channel', 'teams_channel'})
#: A channel input's value for every channel and chat the bot is in ("Anywhere @varic is").
ANYWHERE = '*'


@dataclass(frozen=True)
class Input:
    key: str
    label: str
    kind: Literal['slack_channel', 'teams_channel', 'time', 'text']
    default: str = ''


@dataclass(frozen=True)
class SlackChannel:
    """A channel of a chat app, Slack's or Teams'."""

    id: str
    name: str

    @classmethod
    def parse(cls, raw: object) -> 'SlackChannel':
        if not (isinstance(raw, dict) and isinstance(raw.get('id'), str) and raw['id'].strip()
                and isinstance(raw.get('name'), str)):  # fmt: skip
            raise ValueError('choose a channel.')
        return cls(raw['id'].strip(), raw['name'].strip())


@dataclass(frozen=True)
class Ref:
    """A trigger config value filled from an input: `Ref('channel', 'id')`, or the zone `Ref('tz')`."""

    input_key: str
    field: str | None = None


@dataclass(frozen=True)
class TriggerSpec:
    kind: str
    config: dict


@dataclass(frozen=True)
class Made:
    agent: dict
    triggers: tuple[dict, ...]
    memory: dict[str, str]


@dataclass(frozen=True)
class Template:
    key: str
    version: int
    title: str
    blurb: str
    category: Literal['slack', 'teams', 'schedule', 'github']
    agent: dict
    triggers: tuple[TriggerSpec, ...] = ()
    memory: dict[str, str] = field(default_factory=dict)
    inputs: tuple[Input, ...] = ()
    needs: frozenset[Need] = frozenset({'provider'})
    try_prompt: str = ''
    setup: str = ''  # what the person does outside Varic once it is made, e.g. wiring a webhook


def parse_inputs(t: Template, raw: dict) -> dict[str, str | SlackChannel]:
    """Request values to typed ones. A key the template does not take is left for `materialize`."""
    kinds = {i.key: i.kind for i in t.inputs}
    parsed = {}
    for key, value in raw.items():
        try:
            parsed[key] = SlackChannel.parse(value) if kinds.get(key) in CHANNELS else value
        except ValueError as exc:
            raise ValueError(f'Input "{key}": {exc}') from None
    return parsed


def _value(i: Input, given: Mapping[str, str | SlackChannel]):
    raw = given.get(i.key, i.default)
    if i.kind in CHANNELS:
        if raw == ANYWHERE:
            return SlackChannel(ANYWHERE, '')
        if not isinstance(raw, SlackChannel):
            raise ValueError(f'Input "{i.key}": choose a channel.')
        return raw
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f'Input "{i.key}": give a value.')
    if i.kind == 'time' and not TIME.fullmatch(raw.strip()):
        raise ValueError(f'Input "{i.key}": the time is HH:MM.')
    return raw.strip()


def _fill(node, values: dict):
    if isinstance(node, Ref):
        value = values[node.input_key]
        return getattr(value, node.field) if node.field else value
    if isinstance(node, dict):
        return {k: _fill(v, values) for k, v in node.items()}
    if isinstance(node, list):
        return [_fill(v, values) for v in node]
    return node


def materialize(t: Template, inputs: Mapping[str, str | SlackChannel], tz: str = '') -> Made:
    stray = set(inputs) - {i.key for i in t.inputs}
    if stray:
        raise ValueError(f'Input "{sorted(stray)[0]}" is not one of this template\'s inputs.')
    values: dict = {'tz': tz or 'UTC'}
    for i in t.inputs:
        value = _value(i, inputs)
        values[i.key] = value
    agent = {'name': t.title, **deepcopy(t.agent)}
    bodies = tuple({'kind': s.kind, 'config': _fill(s.config, values)} for s in t.triggers)
    return Made(agent, bodies, dict(t.memory))
