from __future__ import annotations

from dataclasses import dataclass
from typing import get_args

from django.db import transaction

from agents_core.templates import TEMPLATES, Need, Template, materialize, parse_inputs

from . import (
    agents,
    agents_github,
    agents_login,
    agents_memory,
    agents_triggers,
    chat_channels,
    execution,
    local_box,
)
from .model_catalog_gen import ENDPOINT_PREFIX, ENDPOINT_PROVIDER
from .models import Agent
from .utility_llm import NO_AI, writer

NEED_ORDER = get_args(Need)
#: The need any chat app meets (Slack or Teams).
CHAT = 'chat'
NO_REPOS = 'Choose the repo this agent works on.'
#: Why there is no AI to run on (`Ai.gap`), for an agent with no project.
GAPS = {
    'none': 'Agents need an AI. Connect one, or test your own server.',
    'choose': 'Several AIs are connected and none is chosen. Choose one in Settings → AI providers.',
    'untested': 'Your server is connected, but none of its models has passed Test server yet. '
    'Test your server, then check again.',
}
#: The same, for a project's agent: it runs on the AI the project chose.
PROJECT_GAPS = {**GAPS, 'none': 'Agents run on the AI this project chose. Connect its account.',
                'choose': NO_AI}  # fmt: skip


@dataclass(frozen=True)
class Ai:
    """What a template's agent runs on: `provider` '' follows the project's model (`utility_llm.writer`);
    `gap` says why there is nothing to run on -- 'none', 'choose' or 'untested'."""

    provider: str = ''
    model: str = ''
    gap: str = ''


def _ai(ctx, provider: str = '', model: str = '') -> Ai:
    """The login picked on the sheet, else: a project's agent follows the project's model's provider
    and refuses without one (R577); an agent with no project runs on the only
    login here and asks for a choice among several (R636) -- New agent's rule, never a vendor by
    list order or by a default the sheet does not show. On the user's own server only a model
    that passed Test server runs: the one named, else the default's, else the first tested."""
    logins = [p['id'] for p in agents_login.offered(ctx)]
    chosen = writer(ctx.project, ctx.workspace) or ''
    if provider:
        if provider not in logins:
            return Ai(gap='none')
    elif ctx.project is None:
        if len(logins) != 1:
            return Ai(gap='choose' if logins else 'none')
        provider = logins[0]
    elif not chosen:
        return Ai(gap='choose')
    else:
        provider = agents_login.pick(ctx, '')
        if not provider:
            return Ai(gap='none')
        if provider != ENDPOINT_PROVIDER:
            return Ai()  # it follows the default
    if provider == ENDPOINT_PROVIDER:
        tested = agents_login.tested(ctx)
        default = chosen.removeprefix(ENDPOINT_PREFIX) if chosen.startswith(ENDPOINT_PREFIX) else ''
        model = model or default or next(iter(tested), '')
        if model not in tested:
            return Ai(gap='untested')
    return Ai(provider, model)


class Missing(Exception):
    def __init__(self, missing: list[str], ctx, gap: str):
        gaps = PROJECT_GAPS if ctx.project is not None else GAPS
        need = missing[0]
        super().__init__(gaps[gap] if need == 'provider'
                         else agents_github.no_github() if need == 'github' else hint(need))  # fmt: skip
        self.missing = missing


def hint(need: str) -> str:
    """What to connect for a missing chat need."""
    app = chat_channels.names() if need == CHAT else chat_channels.registry()[need].name
    return f'Connect {app} first.'


def _have(ctx, ai: Ai) -> dict[str, bool]:
    """What the agent being made can use where it would run. GitHub: a connection there (the
    team's in the cloud, the person's own on this computer); the agent picks its repos."""
    chats = {c.id: c.connection(ctx.project, ctx.workspace) is not None
             for c in chat_channels.registry().values()}  # fmt: skip
    return {'provider': not ai.gap, **chats, CHAT: any(chats.values()),
            'github': bool(agents_github.token(ctx))}  # fmt: skip


def _lacks(t: Template, have: dict[str, bool]) -> list[str]:
    return [n for n in NEED_ORDER if n in t.needs and not have[n]]


def offered() -> list[Template]:
    """The templates this server offers: none on this computer that needs a chat app only a hosted
    server can serve (Teams: Microsoft must reach it)."""
    hosted = {c.id for c in chat_channels.registry().values() if c.can('hosted_only')}
    here = local_box.on_this_computer()
    return [t for t in TEMPLATES.values() if not (here and hosted & t.needs)]


def catalog(ctx) -> list[dict]:
    ai = _ai(ctx)
    have = _have(ctx, ai)
    return [{'key': t.key, 'version': t.version, 'title': t.title, 'blurb': t.blurb,
             'category': t.category, 'needs': [n for n in NEED_ORDER if n in t.needs],
             'missing': _lacks(t, have), 'provider_gap': ai.gap,
             'inputs': [{'key': i.key, 'label': i.label, 'kind': i.kind, 'default': i.default}
                        for i in t.inputs],
             'triggers': [{'kind': s.kind} for s in t.triggers],
             'try_prompt': t.try_prompt, 'setup': t.setup} for t in offered()]  # fmt: skip


def _free_name(workspace, title: str) -> str:
    """The title, numbered past the names this workspace's agents already have."""
    taken = {
        n.lower() for n in Agent.objects.filter(workspace=workspace).values_list('name', flat=True)
    }
    name, n = title, 1
    while name.lower() in taken:
        n += 1
        name = f'{title} {n}'
    return name


@dataclass(frozen=True)
class NewTrigger:
    row: dict
    url_once: str | None  # a webhook's URL: only the response to its creation carries it


@dataclass(frozen=True)
class Created:
    agent: Agent
    triggers: tuple[NewTrigger, ...]


def create_from(user, workspace, key: str, inputs: dict, name: str | None = None,
                tz: str | None = None, *, project=None, provider: str = '',
                model: str = '', effort: str = '', repos=()) -> Created:  # fmt: skip
    """An agent made from template `key` in `workspace`, on `project` or on none, the way New
    agent makes one (`agents.create`), on the login, model and effort picked, if any, and
    working on `repos` (a GitHub template: its project's repo when none is picked)."""
    t = next((t for t in offered() if t.key == key), None)
    if t is None:
        raise LookupError('No such template.')
    ctx = (
        execution.of_project(project) if project is not None else execution.of_workspace(workspace)
    )
    ai = _ai(ctx, provider, model)
    if lacks := _lacks(t, _have(ctx, ai)):
        raise Missing(lacks, ctx, ai.gap)
    repos = agents_github.check_repos(list(repos))
    if 'github' in t.needs and not repos and not (project and agents_github.repo(project)):
        raise ValueError(NO_REPOS)
    made = materialize(t, parse_inputs(t, inputs), tz or '')
    fields = {**made.agent, 'name': name if name is not None else _free_name(workspace, t.title),
              **({'repos': repos} if repos else {}), **({'effort': effort} if effort else {})}  # fmt: skip
    if ai.provider:
        fields.update(provider=ai.provider, **({'model': ai.model} if ai.model else {}))
    with transaction.atomic():
        agent = agents.create(user, workspace, fields, project=project, template=t.key,
                              template_version=t.version)  # fmt: skip
        rows = [
            agents_triggers.create(user, {**body, 'agent_id': agent.id}) for body in made.triggers
        ]
        for path, text in made.memory.items():
            agents_memory.edit(agent, path, text)
    return Created(agent, tuple(NewTrigger(r, r.pop('url', None)) for r in rows))
