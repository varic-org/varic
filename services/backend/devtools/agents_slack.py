from __future__ import annotations

import logging
import re

from django.db.models import Q
from django.utils import timezone

from agents_core import routing
from agents_core import triggers as shared

from . import agents_inbox as inbox
from . import (
    agents_router,
    agents_slack_read,
    agents_slack_text,
    this_computer,
)
from .models import Agent, AgentEvent, AgentTrigger, AgentTurn

log = logging.getLogger('varic.devtools')
WATCH_REMINDER = (
    'Reply only if it needs attention from you, given your job. Otherwise answer exactly NOTHING.'
)
NOT_YOURS = ('This message is addressed to someone else, not you. Answer exactly NOTHING unless it '
             'also asks you something.')  # fmt: skip
EDITED = 'Answer only if the change needs a new answer; otherwise answer exactly NOTHING.'
SILENT = 'I gave no answer to a message that needed one. Ask again, or put it another way.'
ANY = '*'


def _usable(rows, mode):
    from credentials_core import row_state, usable

    for c in rows:
        if (c.public_config or {}).get('team_id') and usable(
            row_state(c.public_config, 'slack', mode)
        ):
            return c
    return None


def _rows(**scope):
    from agentbuilder.models import Connection

    return Connection.objects.filter(integration='slack', enabled=True, **scope)


def connection(project=None, workspace=None):
    """The Slack connection a project, or a project-less agent, answers through: its workspace's
    (`connection_scope`: integrations have no project rung). Never another workspace's
    (CONTRACT.md D3). A workspace holds ONE Slack team (R617), so this is THE row, when it is
    usable."""
    from .connection_scope import mode_of, workspace_of
    from .credresolve.store import scope_q

    ws = workspace_of(project, workspace)
    if ws is None:
        return None
    return _usable(_rows().filter(scope_q(None, ws)), mode_of(project))


def for_agent(agent):
    return connection(agent.project, agent.workspace)


def project_for(conn):
    """The one project a connection's workflows answer for: its workspace's only live project.
    None when it has several, or none: a mention names no repo."""
    from .models import Project

    live = list(Project.objects.filter(workspace_id=conn.workspace_id, deleted_at__isnull=True,
                                       cloud_workspace_id=conn.cloud_workspace_id)[:2])  # fmt: skip
    return live[0] if len(live) == 1 else None


def _agents(conn, prefix='agent__') -> Q:
    """The agents a connection answers for: its workspace's live projects' and the workspace's
    agents with no project -- on this computer, its hosted workspace's alone."""
    ws = conn.workspace_id
    return (
        Q(**{f'{prefix}project__workspace_id': ws, f'{prefix}project__deleted_at__isnull': True})
        | Q(**{f'{prefix}project__isnull': True, f'{prefix}workspace_id': ws})
    ) & Q(**{f'{prefix}cloud_workspace_id': conn.cloud_workspace_id})


def _client(conn):
    from agentbuilder.slack import SlackClient

    return SlackClient((conn.secret_config or {}).get('bot_token') or '')


def _triggers(conn, channel, kinds):
    found = list(AgentTrigger.objects.filter(
        _agents(conn), kind__in=kinds, enabled=True, config__channel_id__in=[channel, ANY],
    ).select_related('agent__project'))  # fmt: skip
    named = [t for t in found if t.config.get('channel_id') == channel]
    return named or found


def _say(conn, channel, thread, text) -> None:
    from agentbuilder.slack import SlackError

    try:
        _client(conn).post_message(channel, text, thread_ts=thread)
    except SlackError as exc:
        log.warning('slack post to %s failed: %s', channel, exc)


LINK = re.compile(r'<((?:https?|mailto):[^|>]+)(?:\|[^>]*)?>')  # <url|label> or <url>
CHANNEL = re.compile(r'<#[A-Z0-9]+\|([^>]*)>')  # <#C123|name>
PERSON = re.compile(r'<@([A-Z0-9]+)(?:\|[^>]*)?>')  # <@U123> or <@U123|name>


def plain(text) -> str:
    """Slack's text as typed: links and channels without its markup, and &, < and > as typed (it
    sends them as &amp;, &lt; and &gt;). A mention (<@U123>) stays: the caller reads it."""
    text = CHANNEL.sub(r'#\1', LINK.sub(r'\1', text or ''))
    return text.replace('&lt;', '<').replace('&gt;', '>').replace('&amp;', '&')


def people(conn, text, names=None) -> str:
    """Mentions as the model reads them: the bot's own dropped, a person's as `Name <@U123>`, so
    it knows who is meant and can write <@U123> back to notify them."""
    text = text or ''
    bot = (conn.public_config or {}).get('bot_user_id')
    if not bot and (first := PERSON.match(text.lstrip())):
        bot = first[1]
    names = {} if names is None else names
    out = PERSON.sub(lambda m: '' if m[1] == bot else f'{_name(conn, m[1], names)} <@{m[1]}>', text)
    return re.sub(r'  +', ' ', out).strip()


def _name(conn, uid, names) -> str:
    if uid not in names:
        try:
            u = _api(conn, 'users.info', user=uid)['user']
            names[uid] = u.get('profile', {}).get('display_name') or u.get('real_name') or uid
            names[f'tz:{uid}'] = u.get('tz') or ''
        except ValueError:
            names[uid] = uid
    return names[uid]


def resolve(event) -> inbox.Addressed:
    """The inbox's Slack resolver: which agent a message is for, which chat (its thread), and
    what it tells the agent. A mention no agent takes, from the hosted webhook, goes on to the
    Slack workflow once the drop has committed."""
    from agentbuilder.tasks_slack import _resolve_slack_connection

    body = {k: v for k, v in event.payload.items() if k not in ('kind', 'otherwise')}
    then = None
    if event.payload.get('otherwise') == 'workflow':
        from agentbuilder.tasks import process_slack_mention

        then = lambda: process_slack_mention(body)  # noqa: E731
    conn = _resolve_slack_connection(body.get('team_id'), body.get('channel'))
    if conn is None or not this_computer.may_run(conn):
        raise inbox.Drop('No Slack connection here takes it.', then)
    with this_computer.acting_for(conn):
        to = (on_mention if event.payload.get('kind') == 'mention' else on_message)(conn, body)
    if to is None:
        raise inbox.Drop('No agent takes this message.', then)
    return to


def on_mention(conn, event) -> inbox.Addressed | None:
    """An @mention: the agent whose trigger owns the channel, or whose thread it is."""
    event = {**event, 'text': plain(event.get('text'))}
    found = _triggers(conn, event.get('channel') or '', ['mention', 'router'])
    if to := _to_thread_agent(conn, event, found):
        return to
    if not found:
        return None
    t = winner(found)
    return (_route if t.kind == 'router' else _address)(conn, t, event)


def on_message(conn, event) -> inbox.Addressed | None:
    """A plain channel message: `match` triggers whose words it contains, and, for a new top-level
    message, `watch` triggers (their words, if any, and the decision model's say)."""
    event = {**event, 'text': plain(event.get('text'))}
    bot = (conn.public_config or {}).get('bot_user_id')
    text = event.get('text') or ''
    if bot and f'<@{bot}' in text and f'<@{bot}' not in event.get('edited_from', ''):
        raise inbox.Drop('The mention of the same message is handled instead.')
    if 'edited_from' in event:
        return _to_thread_agent(conn, event, [])

    def says(t):
        return any(w.lower() in text.lower() for w in t.config.get('words') or [] if w)

    channel = event.get('channel') or ''
    hit = [t for t in _triggers(conn, channel, ['match']) if says(t)]
    if to := _to_thread_agent(conn, event, hit):
        return to
    if event.get('thread_ts') in (None, '', event.get('ts')):
        hit += [t for t in _triggers(conn, channel, ['watch'])
                if (says(t) or not t.config.get('only_words')) and _worth(t, text)]  # fmt: skip
    return _address(conn, winner(hit), event) if hit else None


def _worth(t, text) -> bool:
    from . import decide

    project, workspace = t.agent.project, t.agent.workspace
    if not decide.which(project, workspace)[0]:
        return True
    try:
        sure = decide.predicate(project, f'Does this Slack message need attention from someone '
                                f'watching the channel for: {t.config.get("prompt") or "anything"}?',
                                {'message': text[:4000]}, workspace)  # fmt: skip
    except ValueError:
        return True
    return sure >= 0.5


def _to_thread_agent(conn, event, found) -> inbox.Addressed | None:
    target = _thread(conn, event)
    last = (AgentTurn.objects.filter(_agents(conn), reply_to=target)
            .select_related('agent__project', 'trigger').order_by('-id').first())  # fmt: skip
    if last is None:  # the thread's first message may still wait for its chat's run
        last = (AgentEvent.objects.filter(_agents(conn), source=AgentEvent.Source.SLACK,
                                          status=AgentEvent.Status.PENDING,
                                          payload__channel=target['channel'],
                                          payload__thread_ts=target['thread_ts'])
                .select_related('agent__project', 'trigger').order_by('-id').first())  # fmt: skip
    if last is None:
        return None
    mine = last.trigger if last.trigger and 'session' not in last.trigger.config else None
    t = mine or (found[0] if found else None)
    if t and t.config.get('skip_others') and _for_someone_else(conn, event.get('text') or ''):
        raise inbox.Drop('It is for someone else in the thread.')
    return _address(conn, t, event, agent=last.agent)


def _for_someone_else(conn, text) -> bool:
    bot = (conn.public_config or {}).get('bot_user_id')
    first = PERSON.match(text.lstrip())
    return bool(first) and first[1] != bot and not (bot and f'<@{bot}' in text)


def _who(conn, uid, names) -> str:
    return f'{_name(conn, uid, names)} <@{uid}>' if uid else 'someone'


def winner(found):
    """The one trigger a new message starts when several catch it: a router (it picks among
    agents), else the newest. `found` already prefers triggers naming the channel (_triggers)."""
    routers = [t for t in found if t.kind == 'router']
    return max(routers or found, key=lambda t: t.pk)


def _thread(conn, event) -> dict:
    return {'project_id': conn.project_id, 'channel': event.get('channel'),
            'thread_ts': event.get('thread_ts') or event.get('ts')}  # fmt: skip


def _earlier(agent, target, t, dm=False):
    earlier = AgentTurn.objects.filter(agent=agent, reply_to=target).order_by('id').first()
    if earlier is None and t and t.kind == 'watch':
        earlier = AgentTurn.objects.filter(trigger=t, agent=agent).order_by('-id').first()
    if earlier is None and dm:
        earlier = (AgentTurn.objects.filter(agent=agent, reply_to__channel=target['channel'])
                   .order_by('-id').first())  # fmt: skip
    return earlier


def _address(conn, t, event, agent=None, info=None) -> inbox.Addressed:
    """This message, said to `agent` (the trigger's own by default; with no trigger, the thread's
    agent). A thread is one chat: a follow-up in it continues the chat. A direct message
    continues the chat of the last one."""
    agent = agent or t.agent
    target = _thread(conn, event)
    names = {}
    prompt = people(conn, event.get('text'), names) or 'Hello'
    sender = _who(conn, event.get('user'), names)
    tz = names.get(f'tz:{event.get("user")}') or ''
    not_yours = False
    if t and t.kind == 'watch':
        prompt = f'New message in the channel from {sender}:\n{prompt}\n\n({WATCH_REMINDER})'
    elif event.get('user'):
        prompt = f'{sender}{f" (time zone {tz})" if tz else ""}: {prompt}'
        # A direct message is to the agent alone, whoever it names.
        if not_yours := not event.get('dm') and _for_someone_else(conn, event.get('text') or ''):
            prompt += f'\n\n({NOT_YOURS})'
    edit = 'edited_from' in event
    if edit:
        was = people(conn, plain(event['edited_from']), names)
        prompt += f'\n\n(This edits their earlier message, which said: "{was}". {EDITED})'
    # A top-level mention arrives with thread_ts = ts.
    if target['thread_ts'] != event.get('ts'):
        prompt = agents_slack_read.thread_prefix(conn, event, target, agent, names) + prompt
    named = t and t.config.get('channel_id') != ANY and t.config.get('channel_name')
    if info is None:
        info = agents_slack_read.channel_info(conn, event.get('channel') or '')
    channel = named or info.get('name') or event.get('channel') or ''
    dm = event.get('dm') or info.get('is_im')
    where = agents_slack_text.where(channel, (info.get('topic') or {}).get('value') or '', dm)
    origin = 'Slack DM' if dm else f'Slack #{channel}'
    bot = (conn.public_config or {}).get('bot_user_id')
    text = event.get('text') or ''
    unmarked = edit or (t and t.kind == 'watch')
    tagged = not unmarked and (event.get('dm') or not bot or f'<@{bot}' in text)
    if t:
        AgentTrigger.objects.filter(pk=t.pk).update(last_fired_at=timezone.now())
    if tagged:
        _seen(conn, event)
    return inbox.Addressed(
        agent=agent, text=prompt, trigger=t,
        continues=lambda locked: getattr(_earlier(locked, target, t, dm=dm), 'session', None),
        run={'origin': origin[: shared.MAX_ORIGIN], 'reply_to': target,
             'approvals': t.config.get('approvals', '') if t else ''},
        payload={'tagged': tagged, 'not_yours': not_yours, 'where': where, 'tz': tz,
                 'thread_ts': target['thread_ts']},
    )  # fmt: skip


def _channel_name(conn, channel) -> str:
    return agents_slack_read.channel_info(conn, channel).get('name') or channel


def _seen(conn, event) -> None:
    from agentbuilder.slack import SlackError

    try:
        _client(conn).add_reaction(event.get('channel') or '', event.get('ts') or '', 'eyes')
    except SlackError as exc:  # missing_scope on an install made before reactions:write
        log.warning('slack reaction in %s failed: %s', event.get('channel'), exc)


def _route(conn, t, event) -> inbox.Addressed:
    target = _thread(conn, event)
    routes = t.config.get('routes') or []
    ids = [r['agent_id'] for r in routes]
    taken = (
        AgentTurn.objects.filter(agent_id__in=ids, reply_to=target).select_related('agent').first()
    )
    if taken:
        return _address(conn, t, event, agent=taken.agent)
    info = agents_slack_read.channel_info(conn, event.get('channel') or '')
    try:
        pick = agents_router.classify(t.agent, t.config, people(conn, event.get('text')),
                                      agents_slack_read.router_context(conn, t, event, info))  # fmt: skip
    except Exception as exc:
        _say(conn, event.get('channel'), target['thread_ts'], f'I could not pick an agent: {exc}')
        raise inbox.Drop(f'The router could not pick an agent: {exc}') from None
    if pick['agent_id'] is None:
        _say(conn, event.get('channel'), target['thread_ts'], routing.ask_text(routes))
        raise inbox.Drop('The router asked which agent is meant.')
    # the scope a route is validated against (agents_triggers._routes_ok): the workspace
    agent = Agent.objects.filter(pk=pick['agent_id'], workspace_id=t.agent.workspace_id).first()
    if agent is None:
        raise inbox.Drop('The router picked an agent that is gone.')
    return _address(conn, t, event, agent=agent, info=info)


def reply(turn: AgentTurn) -> None:
    """Post a finished Slack-started turn's answer in its thread, under the agent's name."""
    target = turn.reply_to or {}
    conn = for_agent(turn.agent)
    if conn is None or not target.get('channel'):
        return
    if (turn.settings.get('job') or {}).get('quiet'):
        return
    done = turn.status == AgentTurn.Status.DONE
    said = [e.payload for e in turn.events.filter(source=AgentEvent.Source.SLACK)] or [{}]
    for ts in [p.get('ts') for p in said if p.get('tagged')]:  # every message the run answers
        for method, name in (
            ('reactions.remove', 'eyes'),
            ('reactions.add', 'white_check_mark' if done else 'x'),
        ):
            try:
                _api(conn, method, channel=target['channel'], timestamp=ts, name=name)
            except Exception as exc:
                log.warning('slack %s %s: %s', method, name, exc)
    silent = routing.found_nothing(turn.final_text) or (
        turn.status == AgentTurn.Status.DONE and not (turn.final_text or '').strip()
    )
    watch = turn.trigger_id and turn.trigger.kind == 'watch'
    if silent and said[-1].get('tagged') and not said[-1].get('not_yours'):
        _say(conn, target['channel'], target['thread_ts'], f'*{turn.agent.name}*\n{SILENT}')
        return
    if silent:
        ran = turn.settings.get('job') or {}
        if ran and not ran.get('once') and not AgentTrigger.objects.filter(pk=ran['id']).exists():
            _say(conn, target['channel'], target['thread_ts'],
                 f'*{turn.agent.name}*\nJob {ran["id"]} ({ran.get("what", "")}) has stopped.')  # fmt: skip
        return
    if watch and not done:
        return
    text = turn.final_text or f'I could not finish: {turn.error or turn.status}'
    if not done and turn.settings.get('job'):
        from . import agents_jobs

        text = agents_jobs.failed_text(turn, text)
        if not text:
            return
    for i, part in enumerate(agents_slack_text.parts(text)):
        _say(
            conn,
            target['channel'],
            target['thread_ts'],
            f'*{turn.agent.name}*\n{part}' if not i else part,
        )


def waiting(turn: AgentTurn, card: dict) -> None:
    """A Slack-started run paused on an approval card: its thread hears it, and where to answer."""
    from django.conf import settings

    from . import local_box

    target, project = turn.reply_to or {}, turn.agent.project
    conn = for_agent(turn.agent)
    if conn is None or not target.get('channel'):
        return
    here = local_box.runs_here(project) if project else local_box.on_this_computer()
    base = '' if here else (settings.PUBLIC_APP_URL or '').rstrip('/')
    room = f'project_id={project.pk}&' if project else ''
    where = (f'<{base}/devtools?{room}tab=agents|answer it in varic>' if base
             else 'answer it in the varic app')  # fmt: skip
    asked = str(card.get('text') or '')[:300]
    _say(conn, target['channel'], target['thread_ts'],
         f'*{turn.agent.name}* is waiting for your OK to run `{asked}`: {where}.')  # fmt: skip


def status(project=None, workspace=None) -> dict:
    """The Slack connection shape for the trigger form's channel picker: a project's, or (no
    project) its workspace's."""
    conn = connection(project, workspace)
    if conn is None:
        return {'connected': False, 'team': '', 'bot_user': '', 'socket': 'off', 'shared_from': '',
                'error': '', 'channels': []}  # fmt: skip
    from agentbuilder.tasks_slack import _allowed_channels

    allowed = [c for c in _allowed_channels(conn.public_config) if c != '*']
    named = {c: c for c in allowed}
    mine = {'agent__project': project} if project else {'agent__workspace': workspace}
    kinds = ['mention', 'match', 'router', 'watch']
    for t in AgentTrigger.objects.filter(this_computer.scope_q('agent__'), **mine, kind__in=kinds):
        if t.config.get('channel_id'):
            named[t.config['channel_id']] = t.config.get('channel_name') or t.config['channel_id']
    try:  # names, when the install has channels:read; ids otherwise
        import requests

        resp = requests.get('https://slack.com/api/users.conversations', timeout=10,
                            headers={'Authorization': f'Bearer {_client(conn).token}'},
                            params={'types': 'public_channel,private_channel', 'limit': 200}).json()  # fmt: skip
        named.update({c['id']: c['name'] for c in resp.get('channels') or []})
    except Exception:
        pass
    from . import agents_socket

    error = agents_socket.error(conn)
    shared = 'the workspace' if project and conn.project_id != project.pk else ''
    return {'connected': True, 'team': (conn.public_config or {}).get('team_name') or '',
            'bot_user': 'varic', 'socket': 'error' if error else 'connected', 'error': error,
            'shared_from': shared,
            'channels': [{'id': i, 'name': n} for i, n in named.items()]}  # fmt: skip


HINTS = {'not_in_channel': ': invite the bot to that channel first',
         'channel_not_found': ': no such channel, or the bot is not in it',
         'missing_scope': ': the Slack app lacks a permission; reinstall it'}  # fmt: skip


def _api(conn, method, **params):
    import requests

    post = method in ('chat.postMessage', 'reactions.add', 'reactions.remove')
    resp = requests.request('POST' if post else 'GET', f'https://slack.com/api/{method}', timeout=15,
                            headers={'Authorization': f'Bearer {_client(conn).token}'},
                            **({'json': params} if post else {'params': params})).json()  # fmt: skip
    if not resp.get('ok'):
        why = resp.get('error', 'unknown_error')
        raise ValueError(f'Slack said {why}{HINTS.get(why, "")}.')
    return resp
