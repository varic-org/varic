"""Whether a project has a ticket a runner could claim RIGHT NOW -- one predicate, two readers.

`/runner/next-job-v2/` claims with it; `host_demand` asks it before starting a box runner. A
ticket can be `queued` and still unclaimable (a prerequisite not done, its lane busy, the
project at `GLOBAL_CAP`, no valid credential), and a box that started a runner off
`status='queued'` alone would start one every poll that finds nothing and exits. Two copies of
"claimable" is the near-copy nobody reads, so there is one.

Every shared name is read as `api.<name>`, so a test that patches it on `devtools.api` reaches
this call site too.
"""

from __future__ import annotations

import os

from .issue_key_rule import COMMIT_PREFIX_CAP, claimable
from .model_catalog_gen import ENDPOINT_PREFIX
from .models import DevToolsTicket, Run, RunSession

#: Concurrent runs per project, across every lane.
GLOBAL_CAP = 4
#: A runner that can run a model on the project's own server (it has pi).
ENDPOINT_CAP = 'endpoint'


def own_server_cap() -> int:
    """Runs at once on one own server, across workstreams and projects: one, as within a
    batch (`runner/own_server.py`), unless VARIC_OWN_SERVER_CONCURRENCY raises it."""
    try:
        return max(1, int(os.environ.get('VARIC_OWN_SERVER_CONCURRENCY') or 1))
    except ValueError:
        return 1


def _prereqs_ready(ticket, lane_info) -> bool:
    """A prerequisite counts only if it is `done` AND in the same lane (NULL == NULL is the
    shared General lane). A dangling one blocks: never run against missing work."""
    for pid in ticket.prerequisites or []:
        prereq = lane_info.get(pid)
        if prereq is None:
            return False
        status, stream = prereq
        if status != 'done' or stream != ticket.stream_id:
            return False
    return True


# Projects already told, in this process's log, that their credentials block claims. The
# runner polls every 5 s and a project with nothing connected is a normal state for days —
# the line is worth reading once, and again only after the credentials came back.
_claim_blocked_told: set[int] = set()


def _own_server_of(project, session) -> str | None:
    """The server the lane's harness reaches for its own-server roles, keyed on its canonical
    address ('' when one is named but none is connected); None when no role is on one."""
    from credentials_core.urlguard import canonical

    from . import api
    from .credresolve import pick_server, servers_for

    cfg = api._harness_config(project, override=session.harness if session else None) or {}
    models = (
        cfg.get('worker_model'),
        cfg.get('review_model'),
        *(cfg.get('agent_models') or {}).values(),
    )
    own = next((m for m in models if (m or '').startswith(ENDPOINT_PREFIX)), None)
    if own is None:
        return None
    server = pick_server([s for s, _ in servers_for(project)], own)
    return canonical(server['base_url']) if server.get('base_url') else ''


def _own_server_running(server: str) -> int:
    """RUNNING runs on `server`, across every project: one server, whoever's run it is. Read
    under the claim lock (`runner_claim.next_job_v2`), so two claims never both see room."""
    runs = Run.objects.filter(status=Run.Status.RUNNING).select_related('project', 'session')
    return sum(_own_server_of(r.project, r.session) == server for r in runs)


def warn_claim_blocked_once(project_id: int) -> bool:
    """Log the invalid-credentials refusal the first time for `project_id`; True when it
    was said now. Silent until `claim_unblocked` clears it."""
    if project_id in _claim_blocked_told:
        return False
    _claim_blocked_told.add(project_id)
    from . import api

    api.logger.warning('[devtools] claim blocked: project %s has invalid credentials', project_id)
    return True


def claim_unblocked(project_id: int) -> None:
    """The project's credentials are valid again: the next refusal is news."""
    _claim_blocked_told.discard(project_id)


def pick_lane(project, caps: set[str], *, lock: bool = False):
    """`(lane, candidates, active_streams)` for the first idle, claimable lane, else None.

    `lock` takes `FOR UPDATE SKIP LOCKED` on the queued rows, for the claim that is about to
    move them; a caller only asking the question takes no lock.
    """
    from . import api

    if project.deleted_at is not None or api._ticket_refusal(project):
        return None
    if api._run_gate_enforced(project) and not api._credentials_valid(project):
        warn_claim_blocked_once(project.id)
        return None
    claim_unblocked(project.id)
    if Run.objects.filter(project=project, status=Run.Status.RUNNING).count() >= GLOBAL_CAP:
        return None

    lane_info = {
        t.id: (t.status, t.stream_id)
        for t in DevToolsTicket.objects.filter(project=project).only('id', 'status', 'stream_id')
    }
    queued = DevToolsTicket.objects.filter(project=project, status='queued')
    if lock:
        queued = queued.select_for_update(skip_locked=True, of=('self',))
    candidates = [
        t
        for t in queued.select_related('extracted_ticket').order_by('id')
        if _prereqs_ready(t, lane_info)
    ]
    candidates = claimable(project, candidates, caps)
    if not candidates:
        return None

    # One in-flight run per lane: a real Stream (auto_close=False) is its own lane; every
    # General/auto-drain session shares one.
    running_session_ids = list(
        Run.objects.filter(project=project, status=Run.Status.RUNNING).values_list(
            'session_id', flat=True
        )
    )
    busy_sessions = {
        s.id: s
        for s in RunSession.objects.filter(id__in=[i for i in running_session_ids if i is not None])
    }
    busy_stream_ids = {sid for sid, s in busy_sessions.items() if not s.auto_close}

    general_busy = any(i is None for i in running_session_ids) or any(
        s.auto_close for s in busy_sessions.values()
    )
    # A closed stream is not a lane; neither is one mid-merge (claiming onto its branch would
    # race the rebase). idle/conflict are claimable.
    active_streams = {
        s.id: s
        for s in RunSession.objects.filter(
            id__in={t.stream_id for t in candidates if t.stream_id is not None},
            status=RunSession.Status.ACTIVE,
            merge_state__in=[RunSession.MergeState.IDLE, RunSession.MergeState.CONFLICT],
        )
    }
    # FB-27/FB-30: a stream on the USER's own branch is withheld from a runner that has not
    # advertised `user-branch` -- it would `worktree add -B` the ref and rewind it.
    if api.USER_BRANCH_CAP not in caps:
        withheld = [s.id for s in active_streams.values() if s.user_owned_branch]
        if withheld:
            api.logger.warning(
                '[devtools] project %s: withholding stream(s) %s from a runner without the '
                '%r capability — they work on a user-owned branch. Update the runner.',
                project.id,
                withheld,
                api.USER_BRANCH_CAP,
            )
            active_streams = {
                sid: s for sid, s in active_streams.items() if not s.user_owned_branch
            }

    for t in candidates:
        lane = t.stream_id
        if lane is not None:
            if lane not in active_streams or lane in busy_stream_ids:
                continue
        elif general_busy:
            continue
        own = _own_server_of(project, active_streams.get(lane))
        if own is not None and ENDPOINT_CAP not in caps:
            # Same rule as `user-branch`: a runner without pi would refuse the model.
            api.logger.warning(
                '[devtools] project %s: withholding lane %s from a runner without the %r '
                "capability — its AI runs on the project's own server. Update the runner.",
                project.id,
                lane,
                ENDPOINT_CAP,
            )
            continue
        if own is not None and _own_server_running(own) >= own_server_cap():
            # A self-hosted server batches parallel requests on one machine: no faster, worse.
            continue
        return lane, candidates, active_streams
    return None


def tickets_claimable(project) -> bool:
    """What a box runner would find on its first poll. It advertises `user-branch`,
    `endpoint` and `commit-prefix`: it is the same runner, installed from the same checkout,
    with pi pinned."""
    from . import api

    return pick_lane(project, {api.USER_BRANCH_CAP, ENDPOINT_CAP, COMMIT_PREFIX_CAP}) is not None
