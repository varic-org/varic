"""Teams' agent path: which workspace connection a Teams bot or tenant is, and the inbox's Teams
resolver's shared parts -- which chat a message goes on in (its thread) and what it tells the
agent (`agents_teams_route` picks the trigger).
A workspace holds one Teams tenant, and a tenant one workspace (R617)."""

from __future__ import annotations

from django.utils import timezone

from agents_core import triggers as shared

from . import agents_inbox as inbox
from . import agents_teams_files, agents_teams_read, outside_access, outside_people, teams_client
from .chat_channels import ANY, agents_of, hears
from .models import AgentEvent, AgentTrigger, AgentTurn, OutsidePerson

WATCH_REMINDER = (
    'Reply only if it needs attention from you, given your job. Otherwise answer exactly NOTHING.'
)
NOT_YOURS = ('This message is addressed to someone else, not you. Answer exactly NOTHING unless it '
             'also asks you something.')  # fmt: skip


def _rows(**scope):
    from agentbuilder.models import Connection

    return Connection.objects.filter(integration='teams', enabled=True, **scope)


def _usable(rows):
    from credentials_core import row_state, usable

    from .local_box import plane

    return [c for c in rows if (c.public_config or {}).get('tenant_id')
            and usable(row_state(c.public_config, 'teams', plane()))]  # fmt: skip


def connection(project=None, workspace=None):
    """The Teams connection a project, or a project-less agent, answers through: its
    workspace's, when it is usable. Never another workspace's."""
    from .connection_scope import workspace_of
    from .credresolve.store import scope_q

    ws = workspace_of(project, workspace)
    if ws is None:
        return None
    return next(iter(_usable(_rows().filter(scope_q(None, ws)))), None)


def for_agent(agent):
    return connection(agent.project, agent.workspace)


def _one(rows):
    found = _usable(rows)
    return found[0] if len(found) == 1 else None


def for_app(app_id: str):
    """The workspace connection of the bot `app_id` (a verified token's `aud`); None when no
    workspace, or more than one, holds it."""
    return _one(_rows(project__isnull=True, public_config__app_id=app_id)) if app_id else None


def for_tenant(tenant: str):
    return _one(_rows(project__isnull=True, public_config__tenant_id=tenant)) if tenant else None


def _elsewhere(workspace, **held) -> bool:
    from agentbuilder.models import Connection

    others = Connection.objects.filter(integration='teams', **held).exclude(workspace=workspace)
    return bool(_usable(others))


def bound_elsewhere(tenant: str, workspace) -> bool:
    """Whether a live row of ANOTHER workspace holds Teams tenant `tenant`."""
    return _elsewhere(workspace, public_config__tenant_id=tenant)


def app_elsewhere(app_id: str, workspace) -> bool:
    """Whether a live row of ANOTHER workspace holds the bot `app_id`: two rows on one bot
    would leave Teams' requests for it with nowhere to go."""
    return _elsewhere(workspace, public_config__app_id=app_id)


def triggers(conn, channel, kinds):
    """The live triggers of `kinds` in `channel`, those naming it before those set for any."""
    found = list(AgentTrigger.objects.filter(
        agents_of(conn), kind__in=kinds, enabled=True, config__channel_id__in=[channel, ANY],
    ).select_related('agent__project'))  # fmt: skip
    found = [t for t in found if hears(t, 'teams')]
    return [t for t in found if t.config.get('channel_id') == channel] or found


def _target(body) -> dict:
    return {'conversation': body.get('conversation') or ''}


def to_thread_agent(conn, body, found=()) -> inbox.Addressed | None:
    """The agent whose chat this thread is goes on in it; `found`: the triggers this message
    caught, one of which speaks for a thread no trigger started."""
    target = _target(body)
    last = (AgentTurn.objects.filter(agents_of(conn), reply_to=target)
            .select_related('agent__project', 'trigger').order_by('-id').first())  # fmt: skip
    if last is None:  # the thread's first message may still wait for its chat's run
        last = (AgentEvent.objects.filter(agents_of(conn), source=AgentEvent.Source.TEAMS,
                                          status=AgentEvent.Status.PENDING,
                                          payload__conversation=target['conversation'])
                .select_related('agent__project', 'trigger').order_by('-id').first())  # fmt: skip
    if last is None:
        return None
    mine = last.trigger if last.trigger and 'session' not in last.trigger.config else None
    t = mine or (found[0] if found else None)
    if t and t.config.get('skip_others') and _for_someone_else(body):
        raise inbox.Drop('It is for someone else in the thread.')
    if not body.get('tagged') and (by := mine or _starter(last.agent, target)) and by.quiet:
        raise inbox.Drop('The agent works quietly here: mention it to talk to it.')
    return address(conn, t, body, agent=last.agent)


def _starter(agent, target):
    """What started the agent in this thread, when its last run there has no trigger of its own."""
    turns = AgentTurn.objects.filter(agent=agent, reply_to=target, trigger__isnull=False)
    turn = turns.exclude(trigger__config__has_key='session').select_related('trigger').last()
    return turn and turn.trigger


def _for_someone_else(body) -> bool:
    return bool(body.get('others')) and not body.get('tagged')


def _earlier(agent, target, t):
    earlier = AgentTurn.objects.filter(agent=agent, reply_to=target).order_by('id').first()
    if earlier is None and t and t.one_chat:
        earlier = AgentTurn.objects.filter(trigger=t, agent=agent).order_by('-id').first()
    return earlier


def where(body) -> str:
    return {'personal': 'In a Teams direct message',
            'groupChat': 'In a Teams group chat'}.get(body.get('kind'), 'In a Teams channel')  # fmt: skip


def claim(conn, body, agent) -> dict:
    """Who sent it. Teams is asked who they are when they spoke to the agent, or when its
    workspace answers members only and must know them; it vouches only for someone it says is of
    the connection's own tenant (a guest or federated sender is not)."""
    user, said = body.get('user') or '', {'email': '', 'tenant': ''}
    if user and (body.get('tagged') or outside_access.members_only(agent)):
        said = teams_client.member(conn, body['conversation'], user)
    own = (conn.public_config or {}).get('tenant_id') or ''
    vouched = bool(said['tenant']) and said['tenant'].lower() == own.lower()
    return outside_people.claim('teams', user, body.get('name') or '', said['email'], vouched)


def admit(conn, agent, body, person) -> OutsidePerson | None:
    """`outside_access.check` for this message, its refusal said in the conversation."""
    where = _target(body)
    return outside_access.check(agent, person, asked=bool(body.get('tagged')), thread=where,
                                say=lambda text: teams_client.say(conn, where['conversation'], text))  # fmt: skip


def address(conn, t, body, agent=None) -> inbox.Addressed:
    """This message, said to `agent` (the trigger's own by default). A thread is one chat; a
    direct message conversation is one chat too; a watch hears its channel in one chat."""
    agent = agent or t.agent
    target = _target(body)
    tagged = bool(body.get('tagged'))
    files = agents_teams_files.named(body.get('files') or [])
    who, said = body.get('name') or 'someone', (body.get('text') or ('' if files else 'Hello'))
    said += files
    one_chat = bool(t and t.one_chat and not tagged)
    not_yours = not one_chat and _for_someone_else(body)
    if one_chat:
        prompt = f'New message in the channel from {who}:\n{said}\n\n({WATCH_REMINDER})'
    else:
        prompt = f'{who}: {said}' + (f'\n\n({NOT_YOURS})' if not_yours else '')
    if not one_chat or not body.get('top'):
        prompt = agents_teams_read.thread_prefix(conn, body) + prompt
    origin = {'personal': 'Teams DM', 'groupChat': 'Teams chat'}.get(body.get('kind'),
                                                                    'Teams channel')  # fmt: skip
    person = claim(conn, body, agent)
    seen = admit(conn, agent, body, person)
    if t:
        AgentTrigger.objects.filter(pk=t.pk).update(last_fired_at=timezone.now())
    if tagged:
        teams_client.react(conn, body['conversation'], body['id'], teams_client.EYES)
        teams_client.typing(conn, body['conversation'])
    invoker = person if tagged and body.get('user') else None
    if invoker and seen is None:
        outside_people.record(agent.workspace_id, invoker)
    return inbox.Addressed(
        agent=agent, text=prompt, trigger=t,
        continues=lambda locked: getattr(_earlier(locked, target, t), 'session', None),
        run={'origin': origin[: shared.MAX_ORIGIN], 'reply_to': target,
             'approvals': t.config.get('approvals', '') if t else ''},
        payload={'tagged': tagged, 'not_yours': not_yours, 'where': where(body),
                 **({'quiet': True} if t and t.quiet and not tagged else {}),
                 **({'invoker': invoker} if invoker else {})},
    )  # fmt: skip
