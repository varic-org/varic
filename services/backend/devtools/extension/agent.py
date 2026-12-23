"""A build from the Chrome extension, run by the project's Extension builder agent.

One build is one new chat of that agent. Its message lists the marks with their evidence
(`objective.compose`); the agent changes the code in its own worktree, opens one pull request
(`open_pull_request`) and reports every mark's outcome (`report_results`). The end of that turn
settles the build: done, or failed with a sentence the panel shows.

The agent is a person's to edit. It is made once per project, the first time a build needs it,
and never rewritten here.
"""

from __future__ import annotations

import base64
import json
import logging
import re
from copy import deepcopy

from django.db import transaction

from agents_core.templates import EXTENSION_BUILDER
from core import release
from integrations.tracker import TrackerError

from ..models import Agent, AgentEvent, AgentTurn, ExtensionBuild, ExtensionVerdict, Project
from . import arc, objective, verdicts
from .ingest import entry_ref

log = logging.getLogger('varic.devtools')
TEMPLATE = EXTENSION_BUILDER.key
GROUP, TOOL = 'build_report', 'report_results'
#: The first release whose worker knows the `build_report` tool group.
SINCE = release.parse('2.0.2')
OUTCOMES = ('placed', 'could_not_place')
NOTED = 'noted'
NOTED_REASON = 'A note only: no code change was asked for.'
Status = ExtensionBuild.Status

KEPT = 'The Chrome extension builds with this agent, so it cannot be deleted.'
STAYS = 'The Chrome extension builds with this agent, so it stays on its project.'
OLD_BOX = (
    'The worker this project runs on is too old to build from the Chrome extension. Reinstall '
    'it in Varic (Workers, then Reinstall), then press Build again.'
)
NO_MODEL = (
    'No model is picked for the agent "{name}". Open it in Varic (Agents), pick its model, '
    'then press Build again.'
)
NOT_READY = '{why} Fix this for the agent "{name}" in Varic (Agents), then press Build again.'
APP_CLOSED = (
    'Varic is not running on the computer this project lives on. Open the Varic app there, then '
    'press Build again.'
)
SERVER_OFFLINE = (
    "This project's server is offline, so nothing can build right now. Check it in Varic "
    '(Workers), then press Build again.'
)
WORKER_LOST = (
    'The worker running this build stopped answering before it finished. Check that Varic is '
    'running, then press Build again.'
)
NO_START = 'Varic could not start the agent for this build. Nothing was changed; press Build again.'
NO_REPORT = (
    'The agent finished without reporting what it did with each mark. Open its chat in Varic '
    'to see what it changed.'
)
NO_PR = (
    'The agent changed code but did not open a pull request. Open its chat in Varic and ask '
    'it to open one.'
)
NO_TICKET = (
    'This workspace needs a ticket key on every pull request, and Varic could not create the '
    'ticket for this build: {why} Fix that in Varic, then press Build again.'
)
TICKET_LINE = (
    'Ticket for this build: {key}. Pass it as issue when you call open_pull_request. Do not '
    'create another ticket.'
)
STOPPED = 'This build was stopped before it finished.'
RUN_FAILED = 'The agent could not finish this build: {error}'
TIMED_OUT = 'This build did not finish within 24 hours. Press Build again.'
UNFINISHED = 'the build did not finish'
KEY_LINE = 'Mark key: {}'
RULES = """RULES for every mark above:
- Work the marks in order, top to bottom.
- One commit per mark, so a wrong change can be dropped alone.
- When you are torn between candidate code locations, pick the best-supported one and name the
  runner-up and why you ruled it out in the commit message.
- When a mark says what it applies to, follow it: "only this element" means that one instance
  even when its siblings share the rule, so give it its own selector; "all N matching elements"
  means the shared rule. When it does not say, decide from the change's nature (content: this
  one instance; style: usually the component) and say which you chose in the commit message.
- A mark that is a note only: change no code for it, put the note in the pull request
  description under "Notes from the designer", and report it as noted.
- A mark you cannot place: do not commit for it. Report it as could_not_place with a short
  reason.
- For region and draw marks, the note is about the primary element the box wraps unless the
  note names something else; containers listed as context are not the target.
- A mark's screenshot, when it has one, is among the files sent with this message, named
  mark-<mark key>. Read it before choosing what to change.
- Never widen beyond the marks. Do not tidy neighbouring code.
- Nobody is in this chat while the build runs, so never stop to ask a question. When
  open_pull_request says it needs a ticket key and this message gives none, create the ticket
  with create_issue and pass its key as issue.
- When every mark is worked: call open_pull_request once (skip it when you committed nothing),
  then call report_results once with the outcome of every mark key."""


def box_knows(box) -> bool:
    """This computer, no box, or a dev build (no version) know the tool; else by release."""
    if box is None or box.this_computer:
        return True
    got = release.parse(box.agent_version)
    return got is None or got >= SINCE


def builder(project, user) -> Agent:
    """The project's Extension builder, made the first time a build needs it."""
    from .. import agents, agents_templates, execution, workstream_chat

    with transaction.atomic():
        Project.objects.select_for_update().get(pk=project.pk)
        found = Agent.objects.filter(project=project, template=TEMPLATE).order_by('id').first()
        if found:
            return found
        t = EXTENSION_BUILDER
        name = agents_templates._free_name(project.workspace, f'{t.title} · {project.name}'[:180])
        data = {**deepcopy(t.agent), 'name': name,
                'sandbox': not workstream_chat.local(execution.of_project(project))}  # fmt: skip
        return agents.create(user, project.workspace, data, project=project, template=t.key,
                             template_version=t.version)  # fmt: skip


def kept(agent: Agent, change: dict | None = None) -> str:
    """Why a project's Extension builder cannot be deleted (`change` None) or moved to another
    project. '' for any other agent, and for any other change."""
    if agent.template != TEMPLATE or agent.project_id is None:
        return ''
    if change is None:
        return KEPT
    moves = 'project_id' in change and change['project_id'] != agent.project_id
    return STAYS if moves else ''


def _needs_ticket(project) -> bool:
    """The workspace wants a ticket key in the branch name or the pull request title."""
    from .. import issue_keys

    ws = issue_keys.naming(project)
    return bool(ws.require_issue_key) and bool(
        {'branch', 'pr_title'} & set(ws.issue_key_required_in or [])
    )


def _no_ticket(project, agent) -> str:
    """Why Varic cannot create the ticket a build's pull request needs; '' when it can, or
    when none is needed."""
    from .. import agents_github, tracker_agents

    if not _needs_ticket(project):
        return ''
    repos = agents_github.repos(agent)
    return tracker_agents.refusal(project, project.workspace, repos[0] if repos else '')


def _ticket(build, agent) -> str:
    """The ticket this build's pull request is named after, created now; '' when the workspace
    asks for none."""
    from .. import agents_github, tracker_agents

    if not _needs_ticket(build.project):
        return ''
    repos = agents_github.repos(agent)
    where = build.page_path or build.page_url or 'a page'
    out = tracker_agents.file(
        build.project,
        f'Changes marked on {where} (Chrome extension build #{build.pk})'[:250],
        'A designer marked these changes on the page with the Varic Chrome extension. The pull '
        'request that makes them names this ticket.\n\n— Created by Varic',
        repo=repos[0] if repos else '',
    )
    return out['key']


def refusal(project, user) -> str:
    """Why `project` cannot take a build now, as the panel shows it; '' when it can. Makes the
    agent when it is missing, so there is one to pick a model for."""
    from .. import agents, box_code

    box = project.box
    # A server reads as it does in Workers: offline there is refused here.
    if box is not None and not box.this_computer and not box_code.online(box):
        return SERVER_OFFLINE
    if not box_knows(box):
        return OLD_BOX
    agent = builder(project, user)
    if not agent.model:
        return NO_MODEL.format(name=agent.name)
    try:
        why = agents.refusal(agent, agents.resolve(agent, {}))
    except ValueError as exc:
        why = exc
    if str(why) in (agents.NO_AGENT_HERE, agents.NO_BOX):  # someone is waiting in the panel
        return APP_CLOSED if str(why) == agents.NO_AGENT_HERE else SERVER_OFFLINE
    if why:
        return NOT_READY.format(why=str(why).rstrip('.') + '.', name=agent.name)
    if no := _no_ticket(project, agent):
        return NO_TICKET.format(why=no)
    return ''


def start(build) -> None:
    """ACCEPTED -> RUNNING once: a pending row per mark, then the build's message in a new chat
    of the builder. A build with no active mark ends done at once."""
    from .. import agents_inbox, agents_inbox_keys

    if not arc.claim(build):
        return
    try:
        text = _queue(build)
        if not text:
            return arc._finish(build, Status.DONE)
        agent = builder(build.project, build.created_by)
        if key := _ticket(build, agent):
            text += '\n\n' + TICKET_LINE.format(key=key)
        origin = f'Chrome extension build #{build.pk}'
        event = agents_inbox.post(
            AgentEvent.Source.EXTENSION, key=agents_inbox_keys.of(build.pk),
            agent=agent, text=text, by=build.created_by, approvals='all', origin=origin,
        )  # fmt: skip
    except TrackerError as exc:
        return _end(build, NO_TICKET.format(why=str(exc).rstrip('.') + '.'))
    except Exception:
        log.exception('extension build %s could not start its agent', build.build_id)
        return _end(build, NO_START)
    ExtensionBuild.objects.filter(pk=build.pk).update(agent_turn=event.turn_id)
    if event.turn_id:
        _name(event.turn, origin)


def _name(turn: AgentTurn, title: str) -> None:
    """The build's chat is listed under the build's name, not the first line of its message."""
    from .. import agents

    with transaction.atomic():
        agent = Agent.objects.select_for_update().get(pk=turn.agent_id)
        agents.rename(agent, turn.session, title)


def _queue(build) -> str:
    """A pending ledger row for every active mark the build has none for; the message that
    lists them, or '' when the build carries no active mark."""
    packet = arc._packet_of(build)
    page_of, route_of = arc._page_by_entry(build, packet), arc._route_by_entry(build, packet)
    active = {id(e) for e in packet.active_entries()}
    marks = [(entry_ref(e.entry_id, i), e) for i, e in enumerate(packet.entries) if id(e) in active]
    if not marks:
        return ''
    have = set(ExtensionVerdict.objects.filter(build=build).values_list('entry_id', flat=True))
    for ref, entry in marks:
        if ref not in have:
            verdicts.create_pending(build, ref, mode=entry.mode, route_id=route_of.get(id(entry), ''),
                                    route_path=page_of.get(id(entry), '') or entry.page_path)  # fmt: skip
    return objective.compose(packet, page_of, default_page=build.page_url or build.page_path,
                             rules=RULES, key_line=KEY_LINE)  # fmt: skip


def build_of(turn: AgentTurn) -> ExtensionBuild | None:
    """The build this turn runs, if it runs one."""
    said = turn.events.filter(source=AgentEvent.Source.EXTENSION).exclude(key='').first()
    return ExtensionBuild.objects.filter(pk=int(said.key)).first() if said else None


def groups(turn: AgentTurn, box) -> list:
    """The tool group a build's own turn is offered, on a worker that knows it."""
    return [GROUP] if box_knows(box) and build_of(turn) is not None else []


def tool(turn: AgentTurn, name: str, args: dict) -> str:
    """`report_results`: every mark of the build, each placed or could_not_place. Anything else
    is refused with what to fix, and nothing is recorded."""
    build = build_of(turn)
    if build is None:
        raise ValueError('This chat is not running a Chrome extension build.')
    given = args.get('results')
    if isinstance(given, str):
        try:
            given = json.loads(given)
        except ValueError:
            given = None
    if not isinstance(given, list) or not all(isinstance(r, dict) for r in given):
        raise ValueError('Give results: a list of {key, outcome, reason, commit}.')
    keys = list(ExtensionVerdict.objects.filter(build=build).values_list('entry_id', flat=True))
    notes = verdicts.note_keys(build)
    results, wrong = {}, []
    for r in given:
        key, outcome = str(r.get('key') or ''), str(r.get('outcome') or '')
        reason = str(r.get('reason') or '').strip()
        if outcome == NOTED and key in notes:
            outcome, reason = 'could_not_place', reason or NOTED_REASON
        if key not in keys:
            wrong.append(f'"{key}" is not a mark key of this build')
        elif outcome not in OUTCOMES:
            wrong.append(
                f'{key}: outcome is placed or could_not_place'
                + (' or noted' if key in notes else '')
            )
        elif outcome == 'could_not_place' and not reason:
            wrong.append(f'{key}: say why it could not be placed (reason)')
        results[key] = {'key': key, 'outcome': outcome, 'reason': reason,
                        'sha': str(r.get('commit') or '').strip()}  # fmt: skip
    if missing := [k for k in keys if k not in results]:
        wrong.append('no outcome for ' + ', '.join(missing))
    if wrong:
        raise ValueError('; '.join(wrong) + f'. The mark keys are: {", ".join(keys)}.')
    done = verdicts.record_mark_results(build, list(results.values()))
    _built(build)
    return f'Recorded: {done["placed"]} placed, {done["could_not_place"]} could not be placed.'


def _built(build) -> None:
    """Every mark reported and any change in a pull request: the build is done now, so the panel
    never shows a finished build as still building."""
    build.refresh_from_db()
    rows = ExtensionVerdict.objects.filter(build=build)
    if (
        build.status != Status.RUNNING
        or rows.filter(decision=ExtensionVerdict.Decision.PENDING).exists()
    ):
        return
    if build.pr_url or not rows.filter(decision=ExtensionVerdict.Decision.PLACED).exists():
        arc._finish(build, Status.DONE)


def pr_opened(turn: AgentTurn, url: str) -> None:
    """A pull request opened from a build's chat is the build's, the first one."""
    if not url:
        return
    ExtensionBuild.objects.filter(
        agent_turn__agent_id=turn.agent_id, agent_turn__session=turn.session, pr_url=''
    ).update(pr_url=url[:500])
    if build := build_of(turn):
        ExtensionBuild.objects.filter(pk=build.pk, pr_url='').update(pr_url=url[:500])
        _built(build)
    # A build that failed only for want of a pull request is done once its chat opens one.
    late = ExtensionBuild.objects.filter(
        agent_turn__agent_id=turn.agent_id, agent_turn__session=turn.session,
        status=Status.FAILED, failure_reason=NO_PR, pr_url=url[:500],
    )  # fmt: skip
    for build in late:
        arc._finish(build, Status.DONE)


def settled(turn: AgentTurn) -> None:
    """The build's turn ended (`agents.settle`): the build ends with it."""
    from .. import agents_box

    build = build_of(turn)
    if build is None or build.status != Status.RUNNING:
        return
    rows = ExtensionVerdict.objects.filter(build=build)
    reported = not rows.filter(decision=ExtensionVerdict.Decision.PENDING).exists()
    if turn.status == AgentTurn.Status.CANCELLED:
        return _end(build, STOPPED)
    if turn.status != AgentTurn.Status.DONE:
        if turn.error == agents_box.BOX_LOST:
            return _end(build, WORKER_LOST)
        error = ' '.join((turn.error or 'it stopped without saying why.').split())[:500]
        return _end(build, RUN_FAILED.format(error=error))
    if not reported:
        return _end(build, NO_REPORT, verdicts.NO_OUTCOME_REASON)
    placed = rows.filter(decision=ExtensionVerdict.Decision.PLACED).exists()
    _end(build, NO_PR if placed and not build.pr_url else '')


def _end(build, reason: str, unreported: str = UNFINISHED) -> None:
    """The build is done ('' reason) or failed; a mark nobody reported says so."""
    if ExtensionVerdict.objects.filter(
        build=build, decision=ExtensionVerdict.Decision.PENDING
    ).exists():
        verdicts.record_mark_results(build, [], no_outcome_reason=unreported)
    arc._finish(build, Status.FAILED if reason else Status.DONE, reason)


def reap(cutoff) -> int:
    """Builds older than `cutoff` that never ended fail aloud, and a turn still held is stopped."""
    from .. import agents

    stale = ExtensionBuild.objects.filter(
        status__in=(Status.ACCEPTED, Status.RUNNING), created_at__lt=cutoff, stream__isnull=True
    ).select_related('agent_turn')
    n = 0
    for build in stale:
        turn = build.agent_turn
        if turn is not None and turn.status in agents.ACTIVE:
            agents.cancel(turn)
        build.refresh_from_db()
        if build.status in (Status.ACCEPTED, Status.RUNNING):
            ExtensionBuild.objects.filter(pk=build.pk).update(status=Status.RUNNING)
            build.status = Status.RUNNING
            _end(build, TIMED_OUT)
        n += 1
    return n


def files(turn: AgentTurn) -> list:
    """The build's screenshots for its turn, as a message's files are sent: [{name, data}]
    (base64), named after the mark. One past the caps is named with why it is not there."""
    from .. import agents_slack_in
    from ..api.runner_assets import _mark_assets
    from . import asset_store

    build = build_of(turn)
    if build is None:
        return []
    rows = {a.asset_id: a for a in build.assets.all()}
    out, sent, left = [], 0, agents_slack_in.MAX_BYTES
    for shot in _mark_assets(build):
        row = rows[shot.asset_id]
        ext = row.media_type.rsplit('/', 1)[-1].replace('jpeg', 'jpg')
        n = sum(1 for f in out if f['mark'] == shot.key)
        name = f'mark-{re.sub(r"[^A-Za-z0-9_-]", "_", shot.key)}{f"-{n + 1}" if n else ""}.{ext}'
        if sent >= agents_slack_in.MAX_FILES or row.size > left:
            out.append({'name': name, 'mark': shot.key, 'error': 'too many or too large to send'})
            continue
        try:
            with asset_store.open_stream(row.storage_key) as stream:
                raw = stream.read()
        except Exception as exc:
            log.warning('build %s: screenshot %s not sent: %s', build.build_id, shot.asset_id, exc)
            out.append({'name': name, 'mark': shot.key, 'error': 'not found'})
            continue
        sent, left = sent + 1, left - len(raw)
        out.append({'name': name, 'mark': shot.key, 'data': base64.b64encode(raw).decode()})
    return [{k: v for k, v in f.items() if k != 'mark'} for f in out]


def link(build) -> dict:
    """Where the app opens this build: its agent and the turn that ran it."""
    turn = build.agent_turn
    return {'agent_id': turn.agent_id, 'turn_id': turn.id} if turn else {}
