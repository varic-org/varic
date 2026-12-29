"""Cloud agents' background work: schedules and proactive checks every minute whatever laptop is
closed (`devtools.agents_triggers.tick`, beat row 0141), and Slack — a channel message for
`match` triggers, and a finished turn's answer posted back to its thread. Re-exported from `tasks`; the
`name=` pin is load-bearing (see that package's docstring)."""

from celery import shared_task


@shared_task(name='devtools.tasks.fire_agent_schedules')
def fire_agent_schedules():
    from ..agents_triggers import tick

    return f'fired {tick()} agent schedule(s)'


@shared_task(name='devtools.tasks.post_agent_reply')
def post_agent_reply(turn_id):
    """A turn started in a chat app finished: its answer goes back to the thread."""
    from ..chat_channels import for_turn
    from ..models import AgentTurn

    turn = AgentTurn.objects.select_related('agent__project').filter(pk=turn_id).first()
    if turn is not None and (channel := for_turn(turn)):
        channel.reply(turn)


@shared_task(name='devtools.tasks.list_agent_channel')
def list_agent_channel(agent_id, app, channel):
    """An "always" on a post: the channel joins the agent's list."""
    from ..agents_posts import add

    add(agent_id, app, channel)


@shared_task(name='devtools.tasks.drain_agent_events')
def drain_agent_events():
    """The inbox's wake: waiting agent events become runs (`agents_inbox.drain`)."""
    from ..agents_inbox import drain

    return f'started {drain()} agent run(s)'


def _slack_event(kind, event):
    from .. import agents_inbox
    from .. import agents_inbox_keys as keys

    key = keys.slack(kind, event.get('team_id'), event.get('channel'), event.get('ts'),
                     event.get('edited_from'))  # fmt: skip
    agents_inbox.post(agents_inbox.Source.SLACK, key=key, payload={**event, 'kind': kind})
    agents_inbox.drain()  # a task: it is the worker


# One release: a message or ledger row the earlier version wrote still lands in the inbox.
@shared_task(name='devtools.tasks.agent_slack_mention')
def agent_slack_mention(event):
    _slack_event('mention', event)


@shared_task(name='devtools.tasks.agent_slack_message')
def agent_slack_message(event):
    _slack_event('message', event)
