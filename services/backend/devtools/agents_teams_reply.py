"""A Teams-started turn's way back: its answer, or its wait on an approval, posted in its thread.
The same rules as Slack's (`agents_slack_reply`): no agent name, the bot is the one speaking;
a quiet run posts nothing; a needed answer that never came gets SILENT."""

from __future__ import annotations

from agents_core import routing

from . import agents_teams, agents_teams_out, teams_client
from .chat_pieces import SILENT
from .models import AgentEvent, AgentTrigger, AgentTurn


def varic_link(turn) -> str:
    """Where the run is in the Varic app, '' when this backend has no public address."""
    from django.conf import settings

    from . import local_box

    project = turn.agent.project
    here = local_box.runs_here(project) if project else local_box.on_this_computer()
    base = '' if here else (settings.PUBLIC_APP_URL or '').rstrip('/')
    room = f'project_id={project.pk}&' if project else ''
    return f'{base}/devtools?{room}tab=agents' if base else ''


def reply(turn: AgentTurn) -> None:
    target = turn.reply_to or {}
    conn = agents_teams.for_agent(turn.agent)
    if conn is None or not target.get('conversation') or turn.quiet:
        return
    done = turn.status == AgentTurn.Status.DONE
    said = [e.payload for e in turn.events.filter(source=AgentEvent.Source.TEAMS)] or [{}]
    for p in [p for p in said if p.get('tagged') and p.get('id')]:  # every message it answers
        conv = p.get('conversation') or target['conversation']
        teams_client.react(conn, conv, p['id'], teams_client.EYES, remove=True)
        teams_client.react(conn, conv, p['id'], teams_client.DONE if done else teams_client.FAILED)
    say = lambda text: teams_client.say(conn, target['conversation'], text)  # noqa: E731
    silent = routing.found_nothing(turn.final_text) or (
        done and not (turn.final_text or '').strip()
    )
    watch = turn.trigger_id and turn.trigger.one_chat
    if silent and said[-1].get('tagged') and not said[-1].get('not_yours'):
        return say(SILENT)
    if silent:
        ran = turn.settings.get('job') or {}
        if ran and not ran.get('once') and not AgentTrigger.objects.filter(pk=ran['id']).exists():
            say(f'Job {ran["id"]} ({ran.get("what", "")}) has stopped.')
        return None
    if watch and not done and not any(p.get('tagged') for p in said):
        return None
    text = turn.final_text or f'I could not finish: {turn.error or turn.status}'
    if not done and turn.settings.get('job'):
        from . import agents_jobs

        text = agents_jobs.failed_text(turn, text)
        if not text:
            return None
    agents_teams_out.send(conn, target, text, varic_link(turn))
    return None


def waiting(turn: AgentTurn, card: dict) -> None:
    """A Teams-started run paused on an approval card: its thread hears it, and where to answer."""
    target = turn.reply_to or {}
    conn = agents_teams.for_agent(turn.agent)
    if conn is None or not target.get('conversation') or turn.quiet:
        return
    link = varic_link(turn)
    where = f'[answer it in Varic]({link})' if link else 'answer it in the Varic app'
    cmd = str(card.get('text') or '').strip().replace('```', "'''")
    cmd = f'{cmd[:300]}…' if len(cmd) > 300 else cmd
    cmd = f'`{cmd}`' if '\n' not in cmd and '`' not in cmd else f'\n```\n{cmd}\n```'
    teams_client.say(conn, target['conversation'], f'Waiting for your OK ({where}) to run {cmd}')
