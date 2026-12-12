"""Stopping a ticket that is running, and reporting a run that was ended.

THE STOP. A person presses Stop (or deletes the ticket, or its project): the control plane
marks the job, and this runner asks about its own jobs every few seconds
(`GET /runner/jobs/stop-requests/`, read-only; the 5-minute heartbeat is too slow to carry
it). A named job sets its ticket's Event; `runtime/supervise.py` ends that ticket's CLI
tree inside a quarter second, and no further stage of the ticket starts. A control plane
that has no such route answers 404 and is not asked again.

THE REPORT. `supervise.RunInterrupted` reaches `run_chain` from whichever stage was
running, for a stop, for a CLI that printed nothing for too long, and for a vendor error
that will not heal. `settle` blocks the ticket with that reason. It never resets the tree:
what the CLI had committed stays on the branch, and the ticket is told which.

A sibling of main (see `main._seam_module`); `main.requests` and `main._heartbeat_loop`
are read at call time so the suite's patches on `main` reach them.
"""

import os
import subprocess
import sys
import threading

main = sys.modules['runner.main']
supervise = main._seam_module('runtime.supervise')
RunInterrupted = supervise.RunInterrupted

# ticket id -> the Event its stop sets, for every cell in flight in this process.
_ASKED: dict = {}

# A job with no finished ticket whose every blocked ticket ended one of these ways did
# not finish, even if the CLI committed first. ('infra' with a commit is only ever an
# ended run: a worker that fails by itself is BLOCKED because it committed nothing.)
_ENDED_KINDS = (supervise.STOPPED, supervise.STALLED, supervise.PROVIDER, supervise.OOM)


def poll_seconds() -> float:
    """VARIC_STOP_POLL_S, read at call time."""
    try:
        return max(0.5, float(os.environ.get('VARIC_STOP_POLL_S') or 3))
    except ValueError:
        return 3.0


def start_cell_threads(base_url: str, headers: dict, job_ids: list, ticket_ids: list):
    """Start the cell's two background threads. Returns `(ended, lease_lost)`: set `ended`
    when the cell's work is over and both stop; `lease_lost` is the heartbeat's 409."""
    ended, lease_lost = threading.Event(), threading.Event()
    first = job_ids[0]
    threading.Thread(
        target=main._heartbeat_loop,
        args=(
            f'{base_url}/api/devtools/runner/jobs/{first}/heartbeat/',
            headers,
            ended,
            lease_lost,
        ),
        kwargs={'job_id': first},
        daemon=True,
    ).start()
    ticket_for_job = dict(zip(job_ids, ticket_ids, strict=False))
    _ASKED.update({tid: threading.Event() for tid in ticket_for_job.values()})
    threading.Thread(
        target=_watch, args=(base_url, headers, ticket_for_job, ended), daemon=True
    ).start()
    return ended, lease_lost


def _watch(base_url: str, headers: dict, ticket_for_job: dict, ended) -> None:
    url = f'{base_url}/api/devtools/runner/jobs/stop-requests/'
    params = {'jobs': ','.join(str(j) for j in ticket_for_job)}
    try:
        while not ended.wait(poll_seconds()):
            try:
                resp = main.requests.get(url, params=params, headers=headers, timeout=10)
            except Exception:  # noqa: BLE001 -- the network dropping is not a stop
                continue
            if resp.status_code in (404, 405):
                return
            if resp.status_code != 200:
                continue
            for job_id in (resp.json() or {}).get('stop') or []:
                event = _ASKED.get(ticket_for_job.get(job_id))
                if event is not None and not event.is_set():
                    print(
                        f'[varic-runner] Ticket {ticket_for_job[job_id]}: stop requested '
                        f'(job {job_id}) — ending its CLI.',
                        flush=True,
                    )
                    event.set()
    finally:
        for tid in ticket_for_job.values():
            _ASKED.pop(tid, None)


def enter(tid: str) -> None:
    """This thread now works on `tid`: its CLIs end when that ticket is stopped."""
    supervise.enter(_ASKED.get(tid))


NOTE_MAX = 600  # a ticket's `last_run_note` and `review_note`


def press(kind: str) -> str:
    """What to press on a ticket a run ended on: the blocked panel offers Reset, then Run.
    A vendor's refusal comes back the same until what it names is dealt with."""
    if kind == supervise.PROVIDER:
        return ' After that: Reset, then Run, to try again.'
    return ' Reset, then Run, to try again.'


def fit(text: str, room: int = NOTE_MAX) -> str:
    """`text` in `room` characters. Too long: the vendor's quoted words give way, a whole
    sentence at a time from the front (a quota message names the limit last); the advice
    around them stays whole."""
    if len(text) <= room:
        return text
    start, end = text.find('“'), text.rfind('”')
    try:
        from llm_core.providers import base
    except ImportError:  # llm_core not deployed beside the runner
        base = None
    quote_room = room - start - 1 - (len(text) - end)
    if base is None or not 0 < start < end or quote_room < 40:
        return text[: room - 1].rstrip() + '…'
    return text[: start + 1] + base.fit_words(text[start + 1 : end], quote_room) + text[end:]


def note_for(message: str, tail: str = '') -> str:
    """The reason as a ticket note, ending in `tail` (what was kept, what to press)."""
    return fit(f'⚠ {message}', NOTE_MAX - len(tail)) + tail


def settle(batch, shared, tid: str, ticket: dict, exc, cwd, pre_head, ticket_branch, ticket_wt):
    """Block a ticket whose run was ended, with the reason, keeping what it committed."""
    print(f'[varic-runner] Ticket {tid}: ENDED ({exc.kind}) — {exc.message}', flush=True)
    with shared.result_lock:
        shared.blocked_ids.append(tid)
        shared.batch_errors[tid] = (exc.kind, exc.message)
    branch = ticket_branch or batch.branch
    head = ''
    if cwd and pre_head:
        head = subprocess.run(
            ['git', '-C', cwd, 'rev-parse', 'HEAD'], capture_output=True, text=True, check=False
        ).stdout.strip()
    kept = bool(head) and head != pre_head
    kept_on = f' What it had committed is kept on {branch}.' if kept else ''
    note = note_for(exc.message, kept_on + press(exc.kind))
    main._patch_ticket_status(tid, 'blocked', batch.base_url, batch.headers, note=note)
    if kept:
        try:
            main.requests.patch(
                f'{batch.base_url}/api/devtools/runner/tickets/{tid}/',
                json={'runner_branch': branch},
                headers=batch.headers,
                timeout=10,
            )
        except Exception:  # noqa: BLE001 -- the note already went; the branch is a label
            print(f'[varic-runner] Warning: could not stamp branch on ticket {tid}', flush=True)
    main.record_metric(batch, tid, ticket, 'blocked', {'route': 'agent-loop'})
    if ticket_wt and os.path.exists(ticket_wt):
        # The sub-worktree goes; its branch stays, because the commits are on it.
        main._git(['worktree', 'remove', ticket_wt, '--force'], check=False)


def only_interrupted(batch_result) -> bool:
    errors = batch_result.errors
    return (
        not batch_result.done
        and bool(batch_result.blocked)
        and all(errors.get(tid, ('',))[0] in _ENDED_KINDS for tid in batch_result.blocked)
    )
