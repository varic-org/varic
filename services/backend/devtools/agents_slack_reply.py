"""A Slack-started turn's way back: its answer, or its wait on an approval, posted in its thread."""

from __future__ import annotations

import logging

from agents_core import routing

from . import agents_slack as slack
from . import agents_slack_out, agents_slack_text
from .models import AgentEvent, AgentTrigger, AgentTurn

log = logging.getLogger('varic.devtools')
SILENT = 'I gave no answer to a message that needed one. Ask again, or put it another way.'


def reply(turn: AgentTurn) -> None:
    """Post a finished Slack-started turn's answer in its thread, its data as files
    (`agents_slack_out`). No agent name: the bot is the one speaking."""
    target = turn.reply_to or {}
    conn = slack.for_agent(turn.agent)
    if conn is None or not target.get('channel'):
        return
    if turn.quiet:
        return
    done = turn.status == AgentTurn.Status.DONE
    said = [e.payload for e in turn.events.filter(source=AgentEvent.Source.SLACK)] or [{}]
    for ts in [p.get('ts') for p in said if p.get('tagged')]:  # every message the run answers
        for method, name in (
            ('reactions.remove', 'eyes'),
            ('reactions.add', 'white_check_mark' if done else 'x'),
        ):
            try:
                slack._api(conn, method, channel=target['channel'], timestamp=ts, name=name)
            except Exception as exc:
                log.warning('slack %s %s: %s', method, name, exc)
    silent = routing.found_nothing(turn.final_text) or (
        turn.status == AgentTurn.Status.DONE and not (turn.final_text or '').strip()
    )
    watch = turn.trigger_id and turn.trigger.one_chat
    if silent and said[-1].get('tagged') and not said[-1].get('not_yours'):
        slack._say(conn, target['channel'], target['thread_ts'], SILENT)
        return
    if silent:
        ran = turn.settings.get('job') or {}
        if ran and not ran.get('once') and not AgentTrigger.objects.filter(pk=ran['id']).exists():
            slack._say(conn, target['channel'], target['thread_ts'],
                 f'Job {ran["id"]} ({ran.get("what", "")}) has stopped.')  # fmt: skip
        return
    if watch and not done and not any(p.get('tagged') for p in said):
        return
    text = turn.final_text or f'I could not finish: {turn.error or turn.status}'
    if not done and turn.settings.get('job'):
        from . import agents_jobs

        text = agents_jobs.failed_text(turn, text)
        if not text:
            return
    agents_slack_out.send(conn, target, text)


def waiting(turn: AgentTurn, card: dict) -> None:
    """A Slack-started run paused on an approval card: its thread hears it, and where to answer."""
    from django.conf import settings

    from . import local_box

    target, project = turn.reply_to or {}, turn.agent.project
    conn = slack.for_agent(turn.agent)
    if conn is None or not target.get('channel') or turn.quiet:
        return
    here = local_box.runs_here(project) if project else local_box.on_this_computer()
    base = '' if here else (settings.PUBLIC_APP_URL or '').rstrip('/')
    room = f'project_id={project.pk}&' if project else ''
    where = (f'<{base}/devtools?{room}tab=agents|answer it in varic>' if base
             else 'answer it in the varic app')  # fmt: skip
    slack._say(conn, target['channel'], target['thread_ts'],
         f'Waiting for your OK ({where}) to run {agents_slack_text.code(card.get("text")).rstrip()}')  # fmt: skip
