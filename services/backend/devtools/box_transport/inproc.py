"""The desktop transport: the box is this computer, so the agent's executor runs right here.

No Redis, socket or second service: `call` hands the request to `host_agent.executor.execute`,
the same function a cloud box's channel calls, and returns its reply. The path jail, the
project check, the deadline and the audit line are the executor's own and are not repeated.

**Read-only, by allow-list.** A cloud box answers from a reference clone it owns and may throw
away; here the root is the folder the person works in, with work they have not committed.
`sync` fetches and then runs `checkout --detach --force`, which would discard that work, so it
is refused -- and so is any op not named in `READ_OPS`, including one the executor gains
later. A refusal is a reply (`{'ok': False, 'error': {'code': 'refused', ...}}`), the shape
callers already read a jail refusal in.

The root for a project is `WorkerHostProject.repo_path`, written once at project create
(`devtools/local_box.py`). A project with no path is not assigned, so nothing is read.

`host_agent` is imported HERE AND NOWHERE ELSE in the backend, inside the function: the
hosted image does not ship it (`core/tests/test_host_agent_single_import.py`).
"""

from __future__ import annotations

import threading

from .. import box_rpc
from ..models import WorkerHost, WorkerHostProject

#: Ops that only read: files under the jail, and git plumbing that takes no lock and writes no
#: ref, index or config (`executor_git._ENV` sets `GIT_OPTIONAL_LOCKS=0` on every call).
READ_OPS = frozenset(
    {
        'read',
        'grep',
        'tree',
        'list_dir',
        'exists',
        'head',
        'git_log',
        'git_show',
        'git_diff_stat',
        'git_blame',
        'git_changes',
        'git_default_branch',
        'git_branches',
    }
)
#: Questions answered at once, the cap boxlink holds a cloud box to. Each is waited on by a
#: web thread for up to its deadline, so without a cap slow reads could hold every one of them.
CAP = 8
_slots = threading.BoundedSemaphore(CAP)


def _refused(op) -> dict:
    msg = (
        f'`{str(op)[:40]}` is not a read-only question. On this computer Varic reads your '
        'folder and never changes it.'
    )
    return {'ok': False, 'error': {'code': 'refused', 'msg': msg}}


def _is_read(op) -> bool:
    # `op` is whatever the caller sent: a list or a dict is not hashable, and is not an op.
    return isinstance(op, str) and op in READ_OPS


def _read_only(op, args) -> bool:
    if op != 'batch':
        return _is_read(op)
    items = args.get('items')
    return isinstance(items, list) and all(
        isinstance(item, dict) and _is_read(item.get('op')) for item in items
    )


def is_online(box_id: int) -> bool:
    """This computer is the box, and it is running this code. Any OTHER box row here is a
    server with no channel to this process: reading it as online made it a candidate for a
    workspace's default box, with work queued onto it that nothing would ever claim."""
    return WorkerHost.objects.filter(pk=box_id, this_computer=True).exists()


def call(box_id: int, op: str, args: dict, timeout: float) -> dict:
    from host_agent import executor

    args = args if isinstance(args, dict) else {}
    if not _read_only(op, args):
        return _refused(op)
    box = WorkerHost.objects.filter(pk=box_id, this_computer=True, enabled=True).first()
    if box is None:
        raise box_rpc.BoxOffline('This computer is switched off as a worker.')
    roots = dict(
        WorkerHostProject.objects.filter(host=box, project__in=box.authorised_projects())
        .exclude(repo_path='')
        .values_list('project_id', 'repo_path')
    )
    if not _slots.acquire(blocking=False):
        raise box_rpc.BoxBusy(f'This computer is already answering {CAP} questions.')
    try:
        return executor.execute(
            op,
            args,
            root_resolver=lambda project_id: roots[int(project_id)],
            assigned=list(roots),
            deadline_ms=int(timeout * 1000),
        )
    finally:
        _slots.release()
