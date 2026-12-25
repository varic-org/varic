"""What a workflow run's steps returned is shown only to someone who may use every
still-existing connection a step dialled (`agent_sources.DIALLED` on its trace) or any step
before it did: a later step takes earlier outputs as its inputs. A hidden step keeps its
name, status and numbers; its inputs, outputs, trace and error are not sent, and `hidden_by`
names the connections. Every access decision is `devtools.connection_scope`'s."""

from devtools import connection_scope

from .agent_sources import DIALLED

GONE = 'Run not found'


def _dialled(nr) -> set:
    return {
        i
        for e in nr.trace or ()
        if isinstance(e, dict) and e.get('kind') == DIALLED
        for i in e.get('connection_ids') or ()
    }


def _upto(node_runs) -> list:
    """`[(step, every connection it or a step before it dialled)]`, in run order."""
    out, so_far = [], set()
    for nr in node_runs:
        so_far = so_far | _dialled(nr)
        out.append((nr, so_far))
    return out


def _names(upto, closed, names) -> dict:
    return {
        nr.id: [n for pk, n in names.items() if pk in used] for nr, used in upto if used & closed
    }


def hidden(viewer, node_runs) -> dict:
    """`{node run id: [connection names]}` for each step `viewer` may not see, in run order."""
    upto = _upto(node_runs)
    closed = connection_scope.blocked(viewer, upto[-1][1] if upto else ())
    return _names(upto, closed, connection_scope.named(closed)) if closed else {}


def run_rows(viewer, pairs) -> list:
    """`run_row` for each `(run, row)` of a list, with one access check for them all."""
    ups = [_upto(run.node_runs.all()) for run, _ in pairs]
    closed = connection_scope.blocked(viewer, {i for u in ups if u for i in u[-1][1]})
    names = connection_scope.named(closed) if closed else {}
    return [
        run_row(viewer, run, row, _names(u, closed, names))
        for (run, row), u in zip(pairs, ups, strict=True)
    ]


def run_row(viewer, run, row: dict, closed=None) -> dict:
    """A run's row (list, detail or last-run chip). Its reason, error and failed summary are not
    sent when any step is hidden: the error is the stopping step's, which the row does not name."""
    closed = hidden(viewer, run.node_runs.all()) if closed is None else closed
    names = max(closed.values(), key=len, default=[])  # cumulative: the longest holds them all
    if names:
        row = {**row, 'reason': ''}
        if 'error' in row:
            row['error'] = ''
        if row.get('summary') and run.status == run.Status.FAILED:
            row['summary'] = 'failed'
    return {**row, 'hidden_by': names}


def node_row(row: dict, names: list) -> dict:
    if not names:
        return {**row, 'hidden_by': []}
    out = {**row, 'inputs': {}, 'outputs': {}, 'error': '', 'hidden_by': names}
    if 'trace' in out:
        out['trace'] = []
    return out


def detail(viewer, run, row: dict, node_rows: list) -> dict:
    """A run with its steps, as `viewer` may see them."""
    closed = hidden(viewer, run.node_runs.all())
    return {
        **run_row(viewer, run, row, closed),
        'node_runs': [node_row(r, closed.get(r['id'], [])) for r in node_rows],
    }


def answerable(viewer, run) -> None:
    """A gate waiting in a step `viewer` may not see is one they cannot answer: not found."""
    from ninja.errors import HttpError

    from .models import NodeRun

    node_runs = list(run.node_runs.all())
    closed = hidden(viewer, node_runs)
    waiting = [nr for nr in node_runs if nr.status == NodeRun.Status.AWAITING_APPROVAL]
    if any(nr.id in closed for nr in waiting):
        raise HttpError(404, GONE)


def run_out(viewer, run, trace=None) -> dict:
    """The run detail every run route answers with; `trace`: the one step whose trace is sent."""
    from .api_workflow_ns import aw

    node_runs = list(run.node_runs.all())
    rows = [aw._node_run_row(nr, with_trace=nr.node_id == trace) for nr in node_runs]
    return detail(viewer, run, aw._run_row(run), rows)
