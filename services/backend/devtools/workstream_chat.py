"""A workstream that is built by chatting: one chat of the project's hidden builder agent, working
in its own git worktree on the project's box (the folder on this computer, or the box's clone in
its sandbox). Each turn's changes are a step the box saves and sends with its patches, so reading
a step or all the changes never calls the box. Revert and Ship are jobs for the box
(`host_agent/workstream_unit.py`): Ship pushes the workstream's branch and Varic opens one pull
request for it; a folder on this computer with no GitHub gets its branch moved instead."""

from __future__ import annotations

import requests
from django.db import transaction
from django.utils import timezone

from core import release

from . import (
    agents,
    agents_github,
    agents_inbox,
    agents_issues,
    agents_place,
    agents_review,
    execution,
    host_work,
    issue_key_rule,
    trackers,
)
from .models import Agent, AgentTurn, HostWork, RunSession

TEMPLATE = 'workstream'
#: The marker of a Revert or Ship unit in a `HostWork` of the agents kind.
PARAM = 'workstream'
#: The first release whose worker saves steps with their patches and runs Revert and Ship.
SINCE = release.parse('2.0.1')
TOOLS = ['read', 'ls', 'grep', 'find', 'write', 'edit', 'bash']
OLD_BOX = 'Update the worker this project runs on to build by chat.'
NO_STEPS = 'This workstream has no saved steps yet.'
RUNNING = 'Wait for the running step to finish.'
NO_MODEL = 'Choose a model first.'
PICKS = {'provider', 'model', 'effort'}
BUSY = {'revert': 'A step is being reverted. Wait for it to finish.',
        'ship': 'This workstream is being shipped. Wait for it to finish.'}  # fmt: skip
FAILED = {'revert': 'Could not revert the step.', 'ship': 'Could not ship.'}
BOX_LOST = 'The worker running this stopped answering.'
INSTRUCTIONS = (
    'You build what the person asks for in this repository, straight away, in small complete '
    'steps. A question gets an answer and no edits. A large or unclear request gets a short plan '
    'first, and you wait for a go. Never commit, push or switch branches: Varic saves each of your '
    'replies as a step. Before you end a reply that changed code, run the type check and the '
    'linter this repository uses on what you changed, and the tests you wrote or changed, and fix '
    'what they report; skip a check the repository does not have, and say so when one cannot '
    "run. Your folder is a git worktree: the project's own folder (the first line of `git "
    'worktree list`) holds its installed dependencies. When a check cannot find them, link that '
    "folder's dependency folders (node_modules, .venv and the like) into yours at the same "
    'place; never copy or reinstall them, and never change anything in that folder. End with one '
    'or two sentences on what you changed.'
)
REVERTED = ('(Since your last reply the person undid the changes of this step: "{what}". Those '
            'files are back as they were before it; read them again before you edit.)')  # fmt: skip
State = HostWork.State


class Refused(agents.Conflict):
    pass


def local(ctx) -> bool:
    """Whether the chat works in the project's own folder on this computer, unsandboxed; anywhere
    else it works in the box's clone, in its sandbox."""
    return bool(execution.folder(ctx))


def box_knows(box) -> bool:
    """This computer, no box, or a dev build (no version) know how; else by release."""
    if box is None or box.this_computer:
        return True
    got = release.parse(box.agent_version)
    return got is None or got >= SINCE


def refusal(project) -> str:
    """'' when a workstream of `project` can be built by chatting, else the sentence."""
    return '' if box_knows(project.box) else OLD_BOX


def builder(project, user) -> Agent:
    found = Agent.objects.filter(project=project, template=TEMPLATE).first()
    if found:
        if found.instructions != INSTRUCTIONS:
            found.instructions = INSTRUCTIONS
            found.save(update_fields=['instructions'])
        return found
    data = {'name': f'Workstreams · {project.name}'[:190] + f' #{project.id}', 'tools': TOOLS,
            'instructions': INSTRUCTIONS, 'worktree': True,
            'sandbox': not local(execution.of_project(project))}  # fmt: skip
    return agents.create(user, project.workspace, data, project=project, template=TEMPLATE)


def fixed(agent: Agent, change: dict | None = None) -> str:
    """Why the builder cannot take `change` (None = be deleted): a person picks its model and
    nothing else about it. '' for any other agent, or a change it takes."""
    if agent.template != TEMPLATE or (change is not None and set(change) <= PICKS):
        return ''
    return 'Workstreams are built by this, so only its model can be changed.'


def start(stream: RunSession, user) -> None:
    """Make `stream` a chat-built workstream: it takes the builder's next chat."""
    with transaction.atomic():
        agent = Agent.objects.select_for_update().get(pk=builder(stream.project, user).pk)
        stream.build_session = agents.new_chat(agent)
        stream.build_approvals = agent.approvals
        stream.save(update_fields=['build_session', 'build_approvals', 'updated_at'])


def _stream(agent: Agent, session: int) -> RunSession:
    found = (
        agent.template == TEMPLATE
        and RunSession.objects.filter(project_id=agent.project_id, build_session=session).first()
    )
    if not found:
        raise LookupError('That workstream does not exist.')
    return found


def is_chat(agent: Agent, session: int) -> bool:
    return (
        agent.template == TEMPLATE
        and RunSession.objects.filter(project_id=agent.project_id, build_session=session).exists()
    )


def held(agent: Agent, session: int) -> str:
    """Why this chat's workstream takes no message now: a Revert or Ship is under way, or the
    workspace's ticket rule holds it. '' when nothing does."""
    stream = agent.template == TEMPLATE and RunSession.objects.filter(
        project_id=agent.project_id, build_session=session).first()  # fmt: skip
    if not stream:
        return ''
    if running := _job(stream):
        return BUSY[running.params[PARAM]['op']]
    return issue_key_rule.chat_held(stream)


def stray(agent: Agent, session, review=False) -> str:
    """Why a message for the builder goes nowhere: it is in no workstream's chat. '' when it is,
    or it is Varic's own review."""
    if agent.template != TEMPLATE or review or (session and is_chat(agent, session)):
        return ''
    return 'Open a workstream to send it a message.'


def unpicked(agent: Agent, settings: dict) -> str:
    """Why a message for the builder cannot run: nobody picked its model. '' when one is."""
    return NO_MODEL if agent.template == TEMPLATE and not settings.get('model') else ''


def _headed(stream: RunSession, subject: str) -> str:
    """A commit message Varic writes for the workstream: the workspace's head, then `subject`."""
    head = issue_key_rule.chat_names(stream)['commits']
    return f'{head} {subject}'.strip()


def step_message(turn: AgentTurn) -> str:
    """The commit message of the step `turn` saves."""
    return _headed(_stream(turn.agent, turn.session), ' '.join(turn.prompt.split())[:120])


def ask_as(stream: RunSession, mode: str) -> None:
    """The person set how this chat asks: kept for it, and what their next new workstream starts with."""
    if mode not in agents.APPROVALS:
        raise ValueError('Approvals are ask, auto or all.')
    stream.build_approvals = mode
    stream.save(update_fields=['build_approvals'])
    Agent.objects.filter(project_id=stream.project_id, template=TEMPLATE).update(approvals=mode)


def approvals(agent: Agent, session, given=None) -> str:
    """How a message in a workstream's chat is approved: as `given` for this message, else as
    the person set for the chat. '' for an agent that is not the builder: it follows its own."""
    if agent.template != TEMPLATE:
        return ''
    if given:
        if given not in agents.APPROVALS:
            raise ValueError('Approvals are ask, auto or all.')
        return given
    stream = RunSession.objects.filter(project_id=agent.project_id, build_session=session).first()
    return (stream and stream.build_approvals) or agent.approvals


def forks_from(agent: Agent, session: int) -> list:
    """The branches the chat's worktree starts from, the first that exists: the workstream's
    own, then the one it ships into. None of them: where the box's folder stands."""
    stream = RunSession.objects.filter(project_id=agent.project_id, build_session=session).first()
    if stream is None:
        return []
    target = stream.delivery_base_branch or stream.target_branch
    return [b for b in (stream.base_branch, target) if b]


def _pushes_to(agent: Agent, ctx) -> str:
    """owner/name Ship pushes to and opens the pull request in; '' with no GitHub connected."""
    names = agents_github.repos(agent) if agents_github.token(ctx) else []
    return names[0] if names else ''


def _job(stream: RunSession):
    return HostWork.objects.filter(
        kind=HostWork.Kind.AGENTS, project_id=stream.project_id,
        state__in=(State.QUEUED, State.RUNNING), **{f'params__{PARAM}__stream_id': stream.id},
    ).first()  # fmt: skip


def out(stream: RunSession) -> dict | None:
    if stream.build_session is None:
        return None
    agent = Agent.objects.filter(project_id=stream.project_id, template=TEMPLATE).first()
    if agent is None:
        return None
    sha, at = stream.shipped_sha, stream.shipped_at
    shipped = {'sha': sha, 'at': at.isoformat(), 'pr_url': stream.pr_url} if sha else None
    job = _job(stream)
    live = list(agent.turns.filter(session=stream.build_session, status__in=agents.ACTIVE))
    activity = 'waiting' if any(t.waiting for t in live) else 'working' if live else None
    return {'agent_id': agent.id, 'session': stream.build_session, 'shipped': shipped, 'activity': activity,
            'ships': 'pr' if _pushes_to(agent, execution.of_agent(agent)) else 'branch',
            'busy': job.params[PARAM]['op'] if job else None, 'error': stream.build_error,
            'held': issue_key_rule.chat_held(stream),
            'approvals': stream.build_approvals or agent.approvals}  # fmt: skip


def _file(found: dict, path: str, missing: str) -> dict:
    row = next((f for f in found.get('files', []) if f['path'] == path), None)
    if row is None:
        raise LookupError(missing)
    return {'patch': row.get('patch', ''), 'cut': bool(row.get('cut'))}


def changes(turn: AgentTurn, path: str) -> dict:
    return _file(turn.checkpoint or {}, path, 'That file is not in this step.')


def all_changes(agent: Agent, session: int, path: str = '') -> dict:
    """What the whole chat changed, from the commit it started on to its last saved step; with
    `path`, that file's patch too."""
    found = _stream(agent, session).build_changes
    if not found:
        raise Refused(NO_STEPS)
    listed = agents.without_patches(found)
    if not path:
        return listed
    return {**listed, **_file(found, path, 'That file is not among the changes of this workstream.')}  # fmt: skip


def saved(turn: AgentTurn, made: dict) -> None:
    """The step the box saved for `turn`, and with it all the chat has changed so far."""
    made = dict(made)
    whole = made.pop('all', None)
    AgentTurn.objects.filter(pk=turn.pk).update(checkpoint=made)
    if whole:
        RunSession.objects.filter(
            project_id=turn.agent.project_id, build_session=turn.session
        ).update(build_changes=whole)


def undone_note(turn: AgentTurn) -> str:
    """For the next turn's prompt: the steps undone since the model last answered."""
    if turn.agent.template != TEMPLATE:
        return ''
    notes = []
    for past in turn.agent.turns.filter(session=turn.session, id__lt=turn.id).order_by('-id'):
        if past.source != 'revert':
            break
        notes.append(REVERTED.format(what=past.prompt.removeprefix('Revert: ')))
    return '\n'.join(reversed(notes))


def _queue(stream: RunSession, agent: Agent, job: dict) -> None:
    """One Revert or Ship at a time for a workstream, and none while its chat is answering.
    The unit is queued and the last failure cleared together, so `out` says busy from now."""
    ctx = execution.of_agent(agent)
    if not box_knows(ctx.box):
        raise Refused(OLD_BOX)
    if agents_place.no_box_at_all(ctx):
        raise Refused(agents_place.NO_BOX_YET)
    ws = ctx.workspace.id if ctx.workspace else None
    if not host_work.live_host_exists(ctx.project, HostWork.Kind.AGENTS, ctx.box, ws):
        raise Refused(agents.NO_AGENT_HERE if ctx.runs_here else agents.NO_BOX)
    with transaction.atomic():
        RunSession.objects.select_for_update().get(pk=stream.pk)
        if agent.turns.filter(session=stream.build_session, status__in=agents.ACTIVE).exists():
            raise Refused(RUNNING)
        if running := _job(stream):
            raise Refused(BUSY[running.params[PARAM]['op']])
        RunSession.objects.filter(pk=stream.pk).update(build_error='')
        params = {'agent_id': agent.id,
                  PARAM: {**job, 'stream_id': stream.id, 'session': stream.build_session}}  # fmt: skip
        execution.enqueue(ctx, kind=HostWork.Kind.AGENTS, params=params)


def revert(turn: AgentTurn, user) -> None:
    """Ask the box to undo one step. The undo is a step of its own, so the history only grows."""
    cp = turn.checkpoint or {}
    if not cp.get('files') or cp.get('reverted_by') or cp.get('reverts'):
        raise Refused('This step has nothing to revert.')
    what = ' '.join(turn.prompt.split())[:120]
    job = {'op': 'revert', 'turn_id': turn.id, 'user_id': user.id, 'before': cp['before'],
           'after': cp['after']}  # fmt: skip
    stream = _stream(turn.agent, turn.session)
    _queue(stream, turn.agent, {**job, 'message': _headed(stream, f'Revert: {what}')})


def ship(agent: Agent, session: int) -> None:
    """Ask the box to ship: push the branch for a pull request, or move it in the folder."""
    stream = _stream(agent, session)
    if not stream.base_branch:
        raise LookupError('That workstream does not exist.')
    if not stream.build_changes:
        raise Refused(NO_STEPS)
    if why := issue_key_rule.chat_held(stream):
        raise Refused(why)
    ctx = execution.of_agent(agent)
    repo, here = _pushes_to(agent, ctx), local(ctx)
    if not (repo or here):
        raise Refused(agents_github.no_github())
    _queue(stream, agent, {'op': 'ship', 'branch': stream.base_branch, 'repo': repo, 'local': here})  # fmt: skip


def spec(work: HostWork, ctx) -> tuple[dict, Agent]:
    """What the box runs a Revert or Ship with. The token Ship pushes with is read now and
    never kept on the unit."""
    job = work.params[PARAM]
    agent = Agent.objects.get(pk=work.params['agent_id'])
    out = {PARAM: job, 'agent_id': agent.id, 'session': job['session'],
           'agent': {'sandbox': not local(ctx)}}  # fmt: skip
    if job.get('repo'):
        out['push_token'] = agents_github.token(ctx)
    return out, agent


def on_result(work: HostWork, payload) -> None:
    job, detail = work.params[PARAM], dict(payload.detail or {})
    error = detail.get('error') or ''
    if not payload.ok:
        error = f'{FAILED[job["op"]]} {payload.error or ""}'.strip()
    stream = RunSession.objects.filter(pk=job['stream_id']).first()
    if stream is not None and not error:
        if job['op'] == 'revert':
            _reverted(stream, job, detail['checkpoint'])
        else:
            error = _shipped(stream, job, detail['shipped'], execution.of_work(work))
    if error:
        RunSession.objects.filter(pk=job['stream_id']).update(build_error=error[:500])
    host_work.finish(work, state=State.DONE if payload.ok else State.FAILED,
                     reason='' if payload.ok else str(payload.error or ''),
                     error_kind=payload.error_kind, result={'op': job['op']})  # fmt: skip


def on_lost(work: HostWork) -> None:
    job = work.params[PARAM]
    RunSession.objects.filter(pk=job['stream_id']).update(
        build_error=f'{FAILED[job["op"]]} {BOX_LOST}'
    )
    host_work.finish(work, state=State.FAILED, reason=BOX_LOST, error_kind='host_lost')


def _reverted(stream: RunSession, job: dict, made: dict) -> None:
    turn = AgentTurn.objects.select_related('agent').filter(pk=job['turn_id']).first()
    if turn is None:
        return
    made = dict(made)
    whole = made.pop('all', None)
    with transaction.atomic():
        undo = agents_inbox.note(turn.agent, turn.session, job['message'],
                                 'Reverted that step.', '', {})  # fmt: skip
        undo.source, undo.sent_by_id = 'revert', job.get('user_id')
        undo.checkpoint = {**made, 'reverts': turn.id}
        undo.save(update_fields=['source', 'sent_by', 'checkpoint'])
        turn.checkpoint = {**turn.checkpoint, 'reverted_by': undo.id}
        turn.save(update_fields=['checkpoint'])
        if whole:
            stream.build_changes = whole
            stream.save(update_fields=['build_changes', 'updated_at'])


def _shipped(stream: RunSession, job: dict, done: dict, ctx) -> str:
    """Keep what was shipped; a pushed branch gets its pull request. -> '' or what went wrong
    with the pull request (the push itself stands)."""
    url, error = _pull_request(stream, job, ctx) if done.get('pushed') else ('', '')
    if done['sha'] != stream.shipped_sha:  # shipping nothing new keeps the time
        stream.shipped_sha, stream.shipped_at = done['sha'], timezone.now()
    stream.pr_url = url or stream.pr_url
    stream.save(update_fields=['shipped_sha', 'shipped_at', 'pr_url', 'updated_at'])
    trackers.after_pr(stream.id, url)
    agent = Agent.objects.filter(project_id=stream.project_id, template=TEMPLATE).first()
    if agent is not None:
        agents_review.shipped(agent, stream.build_session)
    return error


def _steps(stream: RunSession, agent: Agent) -> str:
    turns = agent.turns.filter(session=stream.build_session).exclude(checkpoint={}).order_by('id')
    kept = [t for t in turns if not ({'reverts', 'reverted_by'} & set(t.checkpoint))]
    return '\n'.join(f'- {(t.prompt.strip().splitlines() or [""])[0][:200]}' for t in kept)


def _pull_request(stream: RunSession, job: dict, ctx) -> tuple[str, str]:
    """The open pull request of the workstream's branch, opened when there is none: (url, '')
    or ('', why not)."""
    repo, branch, token = job['repo'], job['branch'], agents_github.token(ctx)
    try:
        agent = Agent.objects.get(project_id=stream.project_id, template=TEMPLATE)
        if pr := agents_issues.open_pr_of(repo, token, branch):
            agents_issues.describe_pr(pr, token, _steps(stream, agent))
            return pr['html_url'], ''
        base = (stream.delivery_base_branch or stream.target_branch
                or agents_issues._base(ctx, repo, token))  # fmt: skip
        resp = agents_issues.open_pr(repo, token, title=issue_key_rule.chat_names(stream)['pr_title'], head=branch,
                                     base=base, body=_steps(stream, agent))  # fmt: skip
    except (requests.RequestException, ValueError):
        return '', f'Pushed {branch}, but GitHub could not be reached to open the pull request. Ship again to retry.'  # fmt: skip
    if resp.status_code != 201:
        said = agents_github._json(resp)[:300]
        return '', f'Pushed {branch}; GitHub did not open the pull request ({resp.status_code}): {said}'  # fmt: skip
    return resp.json().get('html_url') or '', ''
