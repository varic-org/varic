"""Cloud agents' background work: schedules and proactive checks every minute whatever laptop is
closed (`devtools.agents_triggers.tick`, beat row 0141), and Slack — a channel message for
`match` triggers, and a finished turn's answer posted back to its thread. Re-exported from `tasks`; the
`name=` pin is load-bearing (see that package's docstring)."""

from celery import shared_task

from .. import this_computer


@shared_task(name='devtools.tasks.fire_agent_schedules')
def fire_agent_schedules():
    from ..agents_triggers import tick

    return f'fired {tick()} agent schedule(s)'


@shared_task(name='devtools.tasks.post_agent_reply')
def post_agent_reply(turn_id):
    """A Slack-started agent turn finished: its answer goes back to the thread."""
    from ..agents_slack import reply
    from ..models import AgentTurn

    turn = AgentTurn.objects.select_related('agent__project').filter(pk=turn_id).first()
    if turn is not None and this_computer.may_run(turn.agent):
        with this_computer.acting_for(turn.agent):  # its workspace's Slack, not the viewed one's
            reply(turn)


@shared_task(name='devtools.tasks.drain_agent_events')
def drain_agent_events():
    """The inbox's wake: waiting agent events become runs (`agents_inbox.drain`)."""
    from ..agents_inbox import drain

    return f'started {drain()} agent run(s)'


def _slack_event(kind, event):
    from .. import agents_inbox
    from .. import agents_inbox_keys as keys

    event = dict(event)
    if event.pop('workflow_otherwise', False):
        event['otherwise'] = 'workflow'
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
