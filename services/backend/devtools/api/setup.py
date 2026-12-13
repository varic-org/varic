"""Cloud setup, on the same five paths the desktop serves.

These existed on the local orchestrator and nowhere here, which is why
`infra/scripts/check_api_parity.py` had five setup failures and the frontend's setup surface had
to be gated to local projects to keep the claim honest. They exist on both planes now; the
parity gate sees them as served on both sides, and `api_parity_declared.py` never had to carry
a row for them.

**The shape differs from local on purpose, and only in one way.** A desktop capture streams SSE
because the work happens in the process serving the request. A cloud capture is a celery task on
a queue, so `capture` accepts and `status` reports. Everything else is the same contract: the
same agent, the same classifier wall, the same runbook and plan out the other end.

**On or off is a DEPLOYMENT fact, read here.** `VARIC_SETUP_CAGE_ENABLED` decides whether this
deployment may start a setup container; `devtools/setup_flag.py` reads it through
`setup_core.flag`, the same parser the container constructor reads, so the advertisement and
the refusal cannot disagree. It defaults ON -- varic is open source, and a self-hoster's setups
run on their own hardware against their own repositories. varic.ai sets it OFF: each cloud
setup leaves ~2 GB of node_modules and image layers idling on the box per repository, and
customer code beside production data is the co-location the 2026-09-16 council refused for that
deployment. `docs/SETUP_CAGE.md` has every knob, and where the worker may run.

**Capture streams the box's own frames.** The box posts its conversation's events on H4 and
this route follows the unit (`devtools/setup_follow.py`), so the page gets the laptop's
transcript, the laptop's `needs_you` asks and the laptop's terminal frame. Stop, a message
(`say`) and an answer ride the capture body exactly as they do on the desktop
(`devtools/setup_inbox.py`). Every refusal
happens before the stream opens, so a refusal is a real HTTP status and not a 200 carrying an
error.

**A project on this computer** (`local_box.runs_here`) takes the same path with the box
agent the app starts as its box. Three things differ, all because there is no cage and no
clone: the deployment's cage flag and the GitHub check do not apply; status says the run is
on this machine, not in a sandbox; and the agent is handed the project's own Claude
credential (`api/host_work.py`). Replay (`/setup/run/`) is refused in its own sentence.
"""

from django.http import JsonResponse, StreamingHttpResponse
from ninja import Body
from ninja.errors import HttpError

from .. import (
    api,
    host_work,
    local_box,
    setup_branch,
    setup_flag,
    setup_follow,
    setup_inbox,
    setup_live,
    setup_pick,
    setup_store,
)
from ..models import ProjectSetupRecipe
from ..schemas import SetupRunbookIn
from .setup_recipe import _out

router = api.router

RunState = ProjectSetupRecipe.RunState

#: Said whenever this deployment's cage is off, in the words a person can act on. Not an error:
#: the box is not allowed to serve this, and a traceback would suggest something broke. Lives in
#: `setup_store` because the TASK says the same thing to a run that was queued before the flag
#: moved, and a task importing a route module is backwards.
_CAGE_OFF = setup_store.CAGE_OFF

#: `/setup/run/` is refused whatever the flag says, and for a different reason: there is no
#: long-lived machine to replay INTO. Its own sentence, because sharing `_CAGE_OFF` would make
#: it lie on a box whose cage is on.
_NO_REPLAY = (
    'Starting this project up needs a machine to start it on, and a cloud project has none of '
    'its own — the sandbox a setup runs in is thrown away afterwards. A teammate running varic '
    'on their own machine can start it today.'
)


#: What the shared frontend may put on the capture body -- the laptop's set (`say` and
#: `answer` are the person talking to the live conversation), plus `follow` (the hand-over
#: `setup_follow.watch` asks for at its bound) and `work_id`/`since`, which ride it. Anything
#: else is refused rather than ignored: an unknown key meant "start a capture" once, and a Stop
#: that became a second capture is how this list came to exist. `replace` and `started` are a
#: desktop one release old (a correction restarted the run then): accepted, and ignored.
_BODY_KEYS = {
    'stop', 'say', 'answer', 'mode', 'approve', 'note', 'follow', 'work_id', 'since',
    'replace', 'started', 'autonomy', 'setup_model', 'replies', 'repo_image',
}  # fmt: skip


def _refuse_unknown(body: dict) -> None:
    unknown = sorted(set(body) - _BODY_KEYS)
    if unknown:
        raise HttpError(
            400,
            'Varic did not start anything. This asked setup for something it does not do '
            'here: ' + ', '.join(unknown) + '.',
        )


def _params(body: dict, project) -> dict:
    """What the person said to this run, as the unit carries it to the box.

    A yes with no note of its own re-runs under the note of the run that asked: answering a
    question is not taking back what you told it (a reload loses the page's copy of it).
    """
    note, secrets, _kept = setup_inbox.lifted(project, str(body.get('note') or '')[:2000])
    approve = [str(a) for a in (body.get('approve') or [])][:50]
    if approve and not note.strip():
        row = _row(project)
        note = str(((row and row.run_detail) or {}).get('note') or '')[:2000]
    return {'note': note, 'approve': approve, **({'secrets': secrets} if secrets else {})}


def _stream(gen) -> StreamingHttpResponse:
    response = StreamingHttpResponse(gen, content_type='text/event-stream')
    response['X-Accel-Buffering'] = 'no'
    response['Cache-Control'] = 'no-cache'
    return response


def _row(project):
    return ProjectSetupRecipe.objects.filter(project=project).first()


@router.get('/setup/status/')
def setup_status(request, project_id: int):
    """What varic knows about running this project, and whether anything is happening. Cheap.

    Two different "no" answers, and they are not interchangeable. `setup_enabled` is a
    PERMISSION the person set on this project; the cage flag is a fact about this DEPLOYMENT.
    A person can act on the first and only an operator can act on the second, so they say
    different sentences.
    """
    project = api.get_project_or_404(request, project_id)
    setup_follow.reap_stopping(project)
    row = _row(project)
    out = _out(row)
    extras = setup_store.status_extras(row)
    # The conversation -- transcript, open questions, its state, `first_time` -- in the
    # laptop's exact keys (`orchestrator.setup_inbox.status`).
    talk = setup_inbox.status(project, row, extras['running'])
    not_offered = _not_offered(project)
    if not_offered:
        # The same shape as every other answer. A surface that reads `can_stop`, `running`
        # or `runbook` off this must not find them missing on the one project that said no.
        return {
            'supported': False,
            'reason': not_offered,
            'recipe': None,
            'runbook': out['runbook'],
            'plan': out['plan'],
            'can_stop': False,
            **extras,
            **talk,
            **host_work.queued_extras(project, 'setup'),
        }
    body = {
        'supported': True,
        'recipe': None,
        'runbook': out['runbook'],
        'plan': out['plan'],
        # A cloud project keeps these in the row, not in a checkout, so there is no path to
        # show and nothing for anyone to commit. The local surface says "commit these two
        # files"; here the honest sentence is that it is already shared.
        'runbook_path': '',
        # FALSE, always, and not a missing feature. `replayable` is what draws "Start it up",
        # and `/setup/run/` here is an unconditional refusal: a cloud project has no long-lived
        # machine to start into, because the sandbox a capture ran in is destroyed at the end of
        # the run. Reporting a plan's commands as replayable put a second primary on the dock
        # whose only possible outcome was a 400.
        'replayable': False,
        # NOT a missing health check -- unreachable by construction. A cloud capture's cage is
        # thrown away at the end of the run, so there is never anything up to be healthy, and a
        # green "this project is running" here would be a lie rather than a feature.
        'healthy': None,
        'health_details': [],
        'where': {'where': 'cage'},
        # TRUE: the run is on a box that streams its agent's frames and obeys a cancel at the
        # next command boundary, so Stop, the correction lane and the transcript are the
        # laptop's. `useSetupGates` reads this one field and nothing else for all three.
        'can_stop': True,
        # Where the run happens, for the words only: a sandbox thrown away after every run, so
        # nothing stays up and "not running now" is the resting state, never a fault.
        'sandboxed': True,
        # The model setup runs on, and what this plane can run (R732).
        'setup_model': setup_pick.block(request, project),
        **extras,
        **talk,
        **host_work.queued_extras(project, 'setup'),
    }
    if local_box.runs_here(project):
        # No cage and nothing thrown away: commands ran on this machine, in a temporary
        # worktree beside the folder, and the deployment's cage flag says nothing about it.
        body.update(where={'where': 'this machine'}, sandboxed=False)
    elif not setup_flag.cage_enabled():
        # Keeps the runbook in the body deliberately. `supported` is what the surface gates
        # its CONTROLS on; a runbook that was recorded before the flag moved is still true, and
        # deleting it from the answer would destroy the only copy a cloud project has.
        body['supported'] = False
        body['reason'] = _CAGE_OFF
    return body


def _not_offered(project) -> str:
    """Why setup is not offered for this project at all, or '': the person turned it off."""
    if not getattr(project, 'setup_enabled', True):
        return 'Setup is turned off for this project.'
    return ''


def _cannot_start(project) -> str:
    """Why a NEW run cannot start, or ''. Here the code is the folder and commands run on
    this machine, so neither the cage flag nor GitHub is asked. Before either: whether it
    has a model setup can run on (`setup_models.refusal`)."""
    from .. import setup_models

    if refused := setup_models.refusal(project):
        return refused
    if local_box.runs_here(project):
        return ''
    if not setup_flag.cage_enabled():
        return _CAGE_OFF
    return _github_refusal(project)


def _github_refusal(project) -> str:
    """Why this project cannot be cloned, said in the request rather than on a worker.

    The clone itself happens on the box that runs setup (HostWork `setup`); Varic keeps no
    copy of the repo. This is the cheap half of the same question, asked where the person is
    standing, so a project that cannot be cloned is refused before any work is queued.
    """
    from ..credresolve import has_github

    if not getattr(project, 'github_repo', ''):
        return 'This project has no connected GitHub repo to boot from.'
    if not has_github(project):
        return 'No usable GitHub token for this project — reconnect the repo.'
    return ''


@router.post('/setup/capture/')
def setup_capture(request, project_id: int, payload: dict = Body(default=None)):
    """Work out how to run this project, in the cage on its box, and talk to it while it does.

    The laptop's flags, the laptop's meaning. `{"stop": true}` sets the unit's cancel, which
    the box turns into the conversation's cancel. `{"say": text}` / `{"answer": {id, value}}`
    to a live unit wait on it (`HostWork.inbox`) for the box's next beat and are answered 202
    JSON; with nothing live, the message starts a run as its first instruction.

    EVERY REFUSAL IS ABOVE THE STREAM. A refusal inside the generator is a 200 carrying an
    error frame, which no caller can tell from a run that failed.
    """
    project = api.get_owned_project_or_404(request, project_id)
    body = payload or {}
    not_offered = _not_offered(project)
    if not_offered:
        raise HttpError(400, not_offered)
    _refuse_unknown(body)
    if body.get('stop'):
        # Claims nothing and starts nothing. Stopping what is not running is not an error.
        frame = {'kind': 'done', 'stopped': True, 'detail': setup_follow.stop(project)}
        return _stream(iter([setup_follow.sse(frame)]))
    if body.get('follow'):
        work = host_work.HostWork.objects.filter(
            pk=int(body.get('work_id') or 0), project=project
        ).first()
        if work is None:
            raise HttpError(400, setup_follow.ROW_GONE)
        return _stream(setup_follow.watch(work.id, since=int(body.get('since') or 0)))
    if body.get('mode') == 'tell':
        # "I'll tell you how": remembered so a reload does not ask again. Starts nothing.
        setup_inbox.choose(project, 'tell')
        return JsonResponse({'mode': 'tell'})
    if 'autonomy' in body:
        # Auto / Manual (R439): remembered, and handed to a live unit's next beat. Starts nothing.
        if body['autonomy'] not in setup_inbox.AUTONOMY:
            raise HttpError(400, 'autonomy is "auto" or "manual".')
        return JsonResponse(setup_inbox.set_autonomy(project, body['autonomy']), status=202)
    if 'repo_image' in body:
        # The repository's own image (asked once per project): set, or '' to be asked again.
        if body['repo_image'] not in setup_inbox.REPO_IMAGE:
            raise HttpError(400, 'repo_image is "yes", "no" or "".')
        return JsonResponse(setup_inbox.set_repo_image(project, body['repo_image']), status=202)
    if 'setup_model' in body:
        # The model setup runs on (R732): remembered, refused under a live run. Starts nothing.
        try:
            return JsonResponse(setup_pick.save(request, project, body['setup_model']), status=202)
        except setup_pick.Refused as exc:
            raise HttpError(exc.status, str(exc)) from exc
    if body.get('replies') is True and setup_live.asked(body.get('say'), project):
        # "What's the status?" (R733): answered here from the box's last snapshot, no model.
        # Only to a client that says it renders the reply (`replies`): an older desktop would
        # read the 202 as queued and never show it, so its question goes to the run as before.
        return JsonResponse(setup_live.answer(project, str(body['say']).strip()), status=202)
    delivered = setup_inbox.deliver(project, body)
    if delivered is not None:
        return JsonResponse(delivered, status=202)
    refusal = _cannot_start(project)
    if refusal:
        raise HttpError(400, refusal)
    # Which branch it runs on, learned and confirmed once before the first run (setup_branch).
    asked, body = setup_branch.gate(project, body)
    if asked is not None:
        return JsonResponse(asked, status=202)
    # A run starts: the model it runs on becomes setup's pick, fixed from here (R732).
    setup_pick.fix_default(project)
    params = {**_params(body, project), **setup_inbox.opening(project, body)}
    # NO BOX YET, SO IT WAITS (R425): queued, not refused, and no stream over a queue nothing
    # is listening to. The run slot is NOT taken -- its lease would sweep a run still waiting
    # for a box -- the box's claim takes it, with the thread this message continues.
    if not host_work.live_host_exists(project, 'setup'):
        work = host_work.enqueue_once(project, params=params)
        setup_inbox.drop_queued(project)
        waiting = host_work.no_host(project)
        host_work.HostWork.objects.filter(pk=work.pk, state=host_work.State.QUEUED).update(
            error_kind='no_host', reason=waiting
        )
        return JsonResponse({'state': 'queued', 'work_id': work.id, 'reason': waiting}, status=202)
    # THE CLAIM IS ONE CONDITIONAL UPDATE. A double press used to clone twice and queue two
    # containers; the second press now loses on the database, which is the only place two web
    # workers can both be looking.
    seed = {'transcript': list(params.get('transcript') or [])}
    if not setup_store.claim(project, origin='manual', detail=seed):
        raise HttpError(400, setup_store.ALREADY_RUNNING)
    try:
        # A ROW ON A QUEUE, not a celery message. The box polls `/host/next-work/` over
        # outbound HTTPS, claims it, and clones for itself.
        work = host_work.enqueue_once(project, params=params)
    except Exception as exc:
        setup_store.release(
            project,
            state=RunState.FAILED,
            reason='Varic could not queue this run, so nothing started. Try again in a moment.',
        )
        raise HttpError(400, 'Varic could not start this run. Try again in a moment.') from exc
    return _stream(setup_follow.watch(work.id))


@router.post('/setup/record/')
def setup_record(request, project_id: int, payload: SetupRunbookIn):
    """Save a runbook a capture produced. Refuses anything that was not seen to work (R370).

    The three refusals live in `devtools/setup_store.py`, not here, because the TASK writes the
    same row when nobody is watching. Two copies of "only record what was seen to work" is one
    copy and one near-copy, and the unattended path is exactly the one where a laxer near-copy
    would never be noticed.
    """
    project = api.get_owned_project_or_404(request, project_id)
    try:
        setup_store.record(
            project,
            runbook=payload.runbook or '',
            plan=payload.plan_of(),
            verified=bool(payload.verified),
            partial=bool(payload.partial),
            by=request.user,
        )
    except setup_store.SetupRefused as exc:
        raise HttpError(400, str(exc)) from exc
    return {'recorded': True, 'shared': True}


@router.post('/setup/run/')
def setup_run(request, project_id: int):
    """Start it up from what was recorded.

    On a laptop this replays the cached commands with no model at all, which is free. There is
    nothing to replay INTO here: a cloud project has no long-lived machine of its own, so the
    container has to be built before anything can run in it. Rather than pretend, this refuses
    and says who can do it today — and it refuses whether or not the cage is on, because the
    cage is not what is missing.
    """
    project = api.get_project_or_404(request, project_id)
    raise HttpError(400, local_box.NO_REPLAY if local_box.runs_here(project) else _NO_REPLAY)


@router.post('/setup/forget/')
def setup_forget(request, project_id: int):
    """Remove what varic knows. Does NOT undo what setup did."""
    project = api.get_owned_project_or_404(request, project_id)
    row = _row(project)
    if row is None:
        return {'forgotten': False, 'note': 'There was nothing recorded for this project.'}
    row.runbook = ''
    row.plan = {}
    row.verified_status = ProjectSetupRecipe.VerifiedStatus.NEVER
    # The run columns too. Forgetting mid-run used to leave `running` behind with nothing
    # to release it, so the page showed a spinner over a project that had just been wiped.
    # A worker still going writes its own ending over this when it lands, which is fine: it
    # ends on the row's terms either way.
    row.run_state = RunState.IDLE
    row.run_origin = ''
    row.run_reason = ''
    row.run_blocked = False
    row.run_detail = {}
    row.run_lease_expires_at = None
    row.save(
        update_fields=[
            'runbook',
            'plan',
            'verified_status',
            'run_state',
            'run_origin',
            'run_reason',
            'run_blocked',
            'run_detail',
            'run_lease_expires_at',
            'updated_at',
        ]
    )
    if local_box.runs_here(project):
        return {'forgotten': True, 'note': local_box.FORGOT}
    return {
        'forgotten': True,
        'note': 'varic has forgotten how to run this project. Anything setup started is '
        'already gone — the sandbox it ran in is thrown away after every run.',
    }
