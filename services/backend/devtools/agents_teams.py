"""Teams' agent path: which workspace connection a Teams bot or tenant is, and the inbox's Teams
resolver -- which agent a message is for, which chat (its thread), and what it tells the agent.
A workspace holds one Teams tenant, and a tenant one workspace (R617)."""

from __future__ import annotations

from django.utils import timezone

from agents_core import triggers as shared

from . import agents_inbox as inbox
from . import teams_client
from .chat_channels import ANY, agents_of
from .models import AgentEvent, AgentTrigger, AgentTurn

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


def resolve(event) -> inbox.Addressed:
    """The inbox's Teams resolver. A thread with an agent's chat goes on in it; a mention or a
    direct message starts the agent whose trigger owns the channel, or one set for any."""
    body = event.payload
    conn = for_tenant(body.get('tenant'))
    if conn is None:
        raise inbox.Drop('No Teams connection here takes it.')
    if to := _to_thread_agent(conn, body):
        return to
    found = _triggers(conn, body.get('channel') or '') if body.get('tagged') else []
    if not found:
        raise inbox.Drop('No agent takes this message.')
    return _address(conn, max(found, key=lambda t: t.pk), body)


def _triggers(conn, channel):
    found = list(AgentTrigger.objects.filter(
        agents_of(conn), kind='mention', enabled=True, config__channel_id__in=[channel, ANY],
    ).select_related('agent__project'))  # fmt: skip
    return [t for t in found if t.config.get('channel_id') == channel] or found


def _target(body) -> dict:
    return {'conversation': body.get('conversation') or ''}


def _to_thread_agent(conn, body) -> inbox.Addressed | None:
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
    t = last.trigger if last.trigger and 'session' not in last.trigger.config else None
    if t and t.config.get('skip_others') and _for_someone_else(body):
        raise inbox.Drop('It is for someone else in the thread.')
    if not body.get('tagged') and t and t.quiet:
        raise inbox.Drop('The agent works quietly here: mention it to talk to it.')
    return _address(conn, t, body, agent=last.agent)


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


def _address(conn, t, body, agent=None) -> inbox.Addressed:
    """This message, said to `agent` (the trigger's own by default). A thread is one chat; a
    direct message conversation is one chat too."""
    agent = agent or t.agent
    target = _target(body)
    prompt = f'{body.get("name") or "someone"}: {body.get("text") or "Hello"}'
    not_yours = _for_someone_else(body)
    if not_yours:
        prompt += f'\n\n({NOT_YOURS})'
    origin = {'personal': 'Teams DM', 'groupChat': 'Teams chat'}.get(body.get('kind'),
                                                                    'Teams channel')  # fmt: skip
    tagged = bool(body.get('tagged'))
    if t:
        AgentTrigger.objects.filter(pk=t.pk).update(last_fired_at=timezone.now())
    if tagged:
        teams_client.react(conn, body['conversation'], body['id'], teams_client.EYES)
        teams_client.typing(conn, body['conversation'])
    return inbox.Addressed(
        agent=agent, text=prompt, trigger=t,
        continues=lambda locked: getattr(_earlier(locked, target, t), 'session', None),
        run={'origin': origin[: shared.MAX_ORIGIN], 'reply_to': target,
             'approvals': t.config.get('approvals', '') if t else ''},
        payload={'tagged': tagged, 'not_yours': not_yours, 'where': where(body),
                 **({'quiet': True} if t and t.quiet and not tagged else {})},
    )  # fmt: skip
