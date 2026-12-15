"""This computer as a box: what lets the desktop profile read a local project's folder.

On the desktop profile (`BOX_RPC_TRANSPORT == 'inproc'`) a LOCAL project created with a
`repo_path` is pointed at one `WorkerHost` row per workspace, "This computer", and the path is
kept on the machine-and-project edge (`WorkerHostProject.repo_path`). `box_code.reader_for`
then reads the folder through `box_rpc` exactly as it reads a cloud box's clone.

The row is marked `WorkerHost.this_computer`, and that column -- not the name -- is what
keeps it from ever being a server. Every workspace has one from the app's first start
(`api/local_host.py`), so an agent with no project can run here too (`execution`). What it IS, since setup runs here:

- It HAS a token, minted by `mint_local_token` for the box-agent child the app starts
  (`POST /host/local-box/`, opened by the app's own token) and by nothing else: no install
  command, no enroll, no `rotate`, no prefix on any screen. A new mint replaces the old one
  outright, so a child the app lost cannot post again.
- It accepts ONE work kind, `setup`, and only for projects that run here (`project.box` is
  this row). It is never handed a ticket or scan unit (`host_demand.derive`): tickets and
  scans are claimed by each project's own runner, with the runner's token.
- It CHECKS IN, every few seconds, and that changes nothing else: a check-in never cuts the
  workspace over to `runs_on='box'` (`api/host.py::host_observed`), the row is never a
  workspace's default box (`boxes._servers`), never a move target or source
  (`box_move.start`), never holds a copy to make or purge (`host_work.enqueue`), and is not
  in the workspace's box list (`api/host.py::list_boxes`).
- The model credential a setup unit is handed is the project's own, direct: there is no
  LLM proxy between two processes on one machine (`api/host_work.py::work_credential`).

Hosted never creates the row and never looks at a path: a folder on the server's own disk is
not something a browser gets to name.
"""

from __future__ import annotations

import os
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import boxes
from .models import Project, RunnerToken, WorkerHost, WorkerHostProject

NAME = 'This computer'

# The runner beside this backend calls it every 5 seconds when idle, every 12 while a
# ticket runs (the merge poll) and every 30 while a ticket and a merge both run (the scan
# poll): `runner/session_mode.py`. So its token is stamped at most every RUNNER_SEEN_EVERY
# (`api.RunnerTokenAuth`), and a stamp older than RUNNER_GONE_AFTER is two of the slowest
# of those polls missed: the runner is gone, said within a minute and not flapping while
# it works. (A hosted fleet runner keeps its five-minute stamp and ten-minute window:
# `extension_builds.RUNNER_OFFLINE_AFTER`. Not this: a stamp per poll is a write per poll.)
# The one gap: a ticket, a scan AND a merge all in flight leave only the five-minute
# heartbeats, and the pane reads "not running" between them.
#: What a surface that calls the API with a KEY answers for a project that runs here on its
#: Claude subscription and has no key. Chat, its summaries, ticket extraction and a
#: workflow's tool-free steps run on the subscription (`subscription_llm`,
#: `agentbuilder.model_access`); the council and extension builds do not yet, and say so
#: by name rather than "add a key in project settings".
NEEDS_API_KEY = (
    '{what} calls Claude with an Anthropic API key and does not run on a Claude '
    'subscription on this computer yet. Add an API key in Settings → AI providers to use it; chat, '
    'tickets, the rulebook and setup keep running on your subscription.'
)

RUNNER_SEEN_EVERY = timedelta(seconds=10)
RUNNER_GONE_AFTER = timedelta(seconds=60)


def on_this_computer() -> bool:
    """Whether THIS BACKEND is the user's own machine: the desktop profile, and nothing a
    client sets. The one question `runs_here` cannot answer, because it is asked before any
    row exists -- the create wizard probing a model server for a project not yet created.
    Hosted is never `inproc`, so an address only a laptop can see is refused there whatever
    the request claims about where the project will run."""
    return settings.BOX_RPC_TRANSPORT == 'inproc'


def dial_plane(project) -> str:
    """The plane a model server is judged on for `project`'s calls: its own, except that
    `local` holds only where this backend IS the user's machine. A server never dials as
    local, whatever a row says, so a private address is judged by the server's own rules
    (R797), never waved through."""
    mode = getattr(project, 'execution_mode', '') or ''
    if mode == 'local' and not on_this_computer():
        return 'cloud'
    return mode


def runs_here(project) -> bool:
    """Whether this project's code and runner are on the machine this backend runs on: it
    is assigned to the box marked `this_computer`. A fact about the rows, never a settings
    read -- hosted creates no such box, so every caller keeps its hosted answer, and a local
    project created without a folder has no box and keeps its refusals."""
    return getattr(project, 'box_id', None) is not None and project.box.this_computer


def needs_api_key(project, what: str, otherwise: str) -> str:
    """`otherwise` -- the surface's own no-key sentence -- unless this project runs here on
    its subscription, where the true sentence is that `what` cannot use one yet."""
    from . import api

    if runs_here(project) and api._spends_subscription(project):
        return NEEDS_API_KEY.format(what=what)
    return otherwise


def runner_seen_at(project):
    """When the runner on this computer last called for `project`, or None if never."""
    token = RunnerToken.objects.filter(project=project).only('last_seen_at').first()
    return token.last_seen_at if token is not None else None


def runner_live(project) -> bool:
    """Whether the runner on this computer is running `project` now."""
    seen = runner_seen_at(project)
    return seen is not None and seen >= timezone.now() - RUNNER_GONE_AFTER


def runner_process_alive(project) -> bool:
    """Whether a runner process for `project` is running on this computer right now.

    Asked of the kernel, not of a timestamp: a runner holds an exclusive `flock` on
    `/tmp/varic-runner-<token[:16]>.lock` for its whole life (`runner/session_mode.py::_lock`,
    one runner per project) and the lock goes when the process does, however it went. That
    covers the app's own runner and one the owner started by hand with the same token.
    A lock file that cannot be read counts as alive: the answer releases work. Windows has no
    runner (it is POSIX-only), so none is alive there."""
    try:
        import fcntl
    except ImportError:
        return False
    for token in RunnerToken.objects.filter(project=project).values_list('token', flat=True):
        try:
            fd = os.open(f'/tmp/varic-runner-{token[:16]}.lock', os.O_RDWR)
        except FileNotFoundError:
            continue
        except OSError:
            return True
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        finally:
            os.close(fd)
    return False


def release_abandoned_work(now) -> dict:
    """At boot: put back every ticket and rulebook scan a runner on this computer was
    holding, if that runner is gone, and end every setup run the box agent held (it died
    with the app). Returns the counts.

    The app owns its runners and they die with it, so after a quit mid-ticket the job sat
    `running` for its whole 30-minute lease with nothing working on it. Here the lease is
    treated as expired and the ordinary reapers do the rest (attempt cap included). A
    project whose runner IS alive is skipped untouched: that runner still holds the job,
    and a second claim would run the ticket twice."""
    from . import ticket_stop
    from .models import ProjectRulebook, RunJob
    from .tasks import rulebook as rulebook_tasks
    from .tasks import runs

    past = now - timedelta(seconds=1)
    alive: dict = {}

    def gone(project) -> bool:
        if project.pk not in alive:
            alive[project.pk] = runner_process_alive(project)
        return not alive[project.pk]

    jobs = 0
    for job in RunJob.objects.filter(
        status=RunJob.Status.RUNNING, project__box__this_computer=True
    ).select_related('project'):
        if gone(job.project):
            RunJob.objects.filter(pk=job.pk, status=RunJob.Status.RUNNING).update(
                lease_expires_at=past
            )
            jobs += runs._requeue_expired(job, now)
    scans = 0
    for rb in ProjectRulebook.objects.filter(
        scan_state='scanning', project__box__this_computer=True
    ).select_related('project'):
        if gone(rb.project):
            scans += ProjectRulebook.objects.filter(pk=rb.pk, scan_state='scanning').update(
                scan_lease_expires_at=past
            )
    if scans:
        rulebook_tasks.reclaim_stale_scans()
    ticket_stop.settle_orphan_runs(now)  # a run whose ticket was deleted has no job left
    return {'jobs': jobs, 'scans': scans, 'setups': end_abandoned_setups()}


def repo_path(project) -> str:
    """The folder a project that runs here was created from, or ''."""
    edge = WorkerHostProject.objects.filter(host_id=project.box_id, project=project).first()
    return edge.repo_path if edge is not None else ''


MISSING, UNREADABLE, NOT_GIT, LINKED = 'missing', 'unreadable', 'not_git', 'linked'


def folder_problem(path: str) -> str:
    """'' when `path` is a folder a project can run in, else which thing is wrong with it.

    THE definition, read by the create check below and by the checklist's folder step
    (`readiness_local._folder`), so the two cannot disagree with each other -- and written
    to be no wider than what the runner starts on (`runner/session_mode.py`: the folder
    exists and its `.git` is a DIRECTORY). So:

    - `LINKED`: `.git` is a file. That is a linked worktree (`git worktree add`) or a
      submodule; the repository itself is elsewhere and the runner refuses the folder.
    - `NOT_GIT`: no `.git`, or a `.git` directory that is not a repository (git's own
      test: `HEAD`, `objects/` and `refs/`). The runner would start on an empty `.git`
      folder and then fail every ticket.

    Read from the disk each time: a folder can be moved, deleted or stop being a
    repository after the project was created."""
    if not path or not os.path.isdir(path):
        return MISSING
    if not os.access(path, os.R_OK | os.X_OK):
        return UNREADABLE
    git_dir = os.path.join(path, '.git')
    if os.path.isfile(git_dir):
        return LINKED
    if not (
        os.path.isfile(os.path.join(git_dir, 'HEAD'))
        and os.path.isdir(os.path.join(git_dir, 'objects'))
        and os.path.isdir(os.path.join(git_dir, 'refs'))
    ):
        return NOT_GIT
    return ''


def repo_path_for(data) -> str:
    """The folder a create asks to read from, checked -- or '' when this create has none
    (hosted, a cloud project, or no path sent). A path that cannot be read is a 422 before
    anything is created."""
    from ninja.errors import HttpError

    path = (data.repo_path or '').strip()
    local = data.execution_mode == Project.ExecutionMode.LOCAL
    if not path or not local or settings.BOX_RPC_TRANSPORT != 'inproc':
        return ''
    if not os.path.isabs(path):
        raise HttpError(422, 'repo_path must be an absolute path to the project folder.')
    problem = folder_problem(path)
    if problem:
        raise HttpError(
            422,
            {
                MISSING: f'There is no folder at {path}.',
                UNREADABLE: f'The folder at {path} cannot be read.',
                NOT_GIT: (
                    f'{path} is not the top folder of a git repository. Pick the folder '
                    'that holds the `.git` folder, or run `git init` in this one.'
                ),
                LINKED: (
                    f'{path} is a linked git worktree or a submodule, not the repository '
                    'itself (its `.git` is a file). Pick the repository’s main folder instead.'
                ),
            }[problem],
        )
    return os.path.realpath(path)


def this_computer(workspace_id) -> WorkerHost:
    """The workspace's "This computer" box, made on first ask: where its local projects and its
    agents with no project run. Desktop profile only -- hosted never creates the row."""
    box, _ = WorkerHost.objects.get_or_create(
        workspace_id=workspace_id,
        this_computer=True,
        # A server that enrolled under this very name keeps it; ours takes the next one.
        defaults={'name': boxes._unique_name(workspace_id, NAME), 'work_kinds': []},
    )
    return box


def attach(project, repo_path: str, default_branch: str = '') -> WorkerHost:
    """Point `project` at this computer and remember where its folder is. Not
    `boxes.set_project_box`: that queues a clone, and the code is already here.

    The project's default branch becomes `default_branch` when the caller names one, else
    the folder's own (R1): a repository on `master` is not recorded as `main`. A folder that
    names none leaves `branch_from` '' -- never learned -- and setup asks."""
    box = this_computer(project.workspace_id)
    Project.objects.filter(pk=project.pk).update(box=box)
    project.box = box
    WorkerHostProject.objects.update_or_create(
        host=box, project=project, defaults={'allowed': True, 'repo_path': repo_path}
    )
    if default_branch:
        # Named by the caller: a pick, and confirmed (`branch_truth`).
        from . import branch_truth

        branch_truth.choose(project, default_branch)
        return box
    branch = detect_default_branch(project)
    if branch:
        Project.objects.filter(pk=project.pk).update(default_branch=branch, branch_from='folder')
        project.default_branch, project.branch_from = branch, 'folder'
    return box


def detect_default_branch(project) -> str:
    """The branch the folder says new work starts from: the clone's recorded origin HEAD,
    else the branch checked out; '' when it names none -- a detached HEAD, a folder git
    cannot read -- and the project keeps what it has."""
    return folder_branch(project).get('branch', '')


def folder_branch(project) -> dict:
    """`executor_git.default_branch` for the folder: `branch` (origin HEAD, else checked
    out), `origin` and `checked_out` (what a setup here runs on), each '' when git cannot
    say; {} when the folder cannot be asked. Through the read-only transport, so nothing is
    changed; only on the desktop profile, where the folder is on this machine."""
    from . import box_rpc

    if settings.BOX_RPC_TRANSPORT != 'inproc':
        return {}
    try:
        reply = box_rpc.call(project.box, 'git_default_branch', {'project_id': project.id})
    except box_rpc.BoxError:
        return {}
    if not reply.get('ok'):
        return {}  # no folder, or not a repository: nothing to confirm, never a detached HEAD
    data = reply.get('data') or {}
    return {k: str(data.get(k) or '') for k in ('branch', 'origin', 'checked_out')}


def branches(project) -> list[str]:
    """The folder's local heads and origin's branches (`executor_git.branches`), asked
    through the read-only transport; [] when git cannot read the folder."""
    from . import box_rpc

    try:
        reply = box_rpc.call(project.box, 'git_branches', {'project_id': project.id})
    except box_rpc.BoxError:
        return []
    return list((reply.get('data') or {}).get('branches') or []) if reply.get('ok') else []


#: How stale the box agent's stamp may be before it counts as not running. It polls every
#: five seconds and its token is stamped every RUNNER_SEEN_EVERY, the runner's rule.
AGENT_GONE_AFTER = RUNNER_GONE_AFTER

#: A setup press with no agent to take it: it waits, and says whose move it is.
AGENT_DOWN = (
    'The part of Varic that runs setup on this computer is not running right now, so this '
    'is waiting rather than running. It starts on its own when Varic has restarted it; '
    'quitting and reopening Varic does that.'
)

#: A setup unit waiting on the project's Claude credential (`host_work.NO_CREDENTIAL`'s
#: place, for a project that spends a subscription).
NO_CREDENTIAL = (
    'Claude is not connected for this project yet. Connect it in Settings → AI providers and setup '
    'starts on its own.'
)

#: `POST /setup/run/` here. Replaying recorded commands needs the box agent to start and
#: keep the project's services, which it does not do yet.
NO_REPLAY = (
    'Starting this project from what was recorded is not available on this computer yet. '
    'Set up again and Varic works it out and starts it; the recorded steps are in the runbook.'
)

FORGOT = (
    'varic has forgotten how to run this project. Setup never changes your folder; anything '
    'it started on this computer stops when its conversation ends or Varic quits.'
)

#: The work the box agent on this computer is given: setup, and agent turns in the person's folder.
LOCAL_KINDS = ['setup', 'agents']


def end_lost_work(box) -> int:
    """End every unit this box holds as lost. Called when nothing can be working on them:
    at boot, and when the app asks for a new token because it has no live agent."""
    from . import host_work_kinds
    from .models import HostWork

    held = HostWork.objects.filter(host=box, state=HostWork.State.RUNNING).select_related('project')
    for work in held:
        host_work_kinds.handler(work.kind).on_lost(work)
    return len(held)


def end_abandoned_setups() -> int:
    """At boot: the box agent died with the app, so whatever it held is over."""
    return sum(end_lost_work(box) for box in WorkerHost.objects.filter(this_computer=True))


def mint_local_token(box) -> str:
    """A fresh token for the box agent the app is about to start, returned once and stored
    only as its hash. The app asks only when it has no live agent for this box, so the old
    token dies here (no `previous_token_hash`: nothing may finish under it) and so does
    whatever the old agent held -- the run slot is free for the next press now, not after
    a ten-minute lease."""
    if not box.this_computer:
        raise ValueError('only "This computer" is given a token this way')
    plaintext = boxes._new_token('vbh')
    with transaction.atomic():
        WorkerHost.objects.filter(pk=box.pk).update(
            token_hash=boxes.hash_token(plaintext),
            previous_token_hash=None,
            rotated_at=None,
            work_kinds=list(LOCAL_KINDS),
            updated_at=timezone.now(),
        )
        end_lost_work(box)
    return plaintext
