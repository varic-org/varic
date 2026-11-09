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


def _slack(event):
    """The Slack row this event is for, when its workspace's work runs here (`this_computer`)."""
    from agentbuilder.tasks_slack import _resolve_slack_connection

    conn = _resolve_slack_connection(event.get('team_id'), event.get('channel'))
    return conn if conn is not None and this_computer.may_run(conn) else None


@shared_task(name='devtools.tasks.agent_slack_mention')
def agent_slack_mention(event):
    """An @mention: an agent takes it when its trigger or its thread says so. From the hosted
    webhook (`workflow_otherwise`), one no agent takes goes to the Slack workflow instead."""
    from agentbuilder.tasks import process_slack_mention

    from ..agents_slack import on_mention

    event = dict(event)
    otherwise = event.pop('workflow_otherwise', False)
    taken = False
    if (conn := _slack(event)) is not None:
        with this_computer.acting_for(conn):
            taken = on_mention(conn, event)
    if not taken and otherwise:
        process_slack_mention(event)


@shared_task(name='devtools.tasks.agent_slack_message')
def agent_slack_message(event):
    """A plain channel message from varic's Slack app: `match` agent triggers."""
    from ..agents_slack import on_message

    if (conn := _slack(event)) is not None:
        with this_computer.acting_for(conn):
            on_message(conn, event)
