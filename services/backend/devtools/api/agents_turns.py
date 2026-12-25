"""One agent turn: read it, its steps and its stream, answer its approvals, stop, retry, steer or
revert it. What it returned is sent only to someone who may see it (`agents_seen`)."""

import json
import time

from django.http import StreamingHttpResponse
from ninja import Body

from .. import agent_usage, agents, agents_seen, workstream_chat
from ..models import AgentTurn
from .agents import call, router, sent_out, turn_or_404

TICK_S, HEARTBEAT_S = 0.5, 15
#: How long one stream may hold a server worker (gunicorn runs a few sync ones). Past it the
#: stream closes and the page polls the turn instead (agentsStream.ts falls back by itself).
STREAM_S = 20


@router.post('/approvals/{approval_id}/')
def answer_approval(request, approval_id: str, data: dict = Body(...)):
    call(agents_seen.approval, request.user, approval_id)
    call(agents.answer, request.user, approval_id, data.get('decision'), bool(data.get('always')))
    return {'answered': True}


@router.get('/turns/{turn_id}/')
def get_turn(request, turn_id: int):
    return agent_usage.with_builds([agents_seen.turn(request.user, turn_or_404(request, turn_id))])[
        0
    ]


@router.get('/turns/{turn_id}/steps/')
def turn_steps(request, turn_id: int, after: int = 0):
    return agents_seen.steps(request.user, turn_or_404(request, turn_id), after)


@router.get('/turns/{turn_id}/stream/')
def turn_stream(request, turn_id: int, after: int = 0):
    """Server-sent events, as the desktop sends them: new steps, the text being written, and
    `done` with the settled turn. Held at most STREAM_S; then the page polls. A turn that comes
    to use a connection the viewer may not use sends one `steps` frame naming it, and no more
    steps or text."""
    turn, viewer = turn_or_404(request, turn_id), request.user

    def events(after=after):
        live, quiet, hid, end = None, 0.0, False, time.monotonic() + STREAM_S
        while time.monotonic() < end:
            fresh = AgentTurn.objects.select_related('agent', 'work').get(pk=turn.pk)
            page = agents_seen.steps(viewer, fresh, after)
            if page['hidden_by'] and not hid:
                hid = True
                yield f'event: steps\ndata: {json.dumps(page)}\n\n'
            elif page['steps']:
                after = page['steps'][-1]['seq']
                yield f'event: steps\ndata: {json.dumps(page)}\n\n'
                quiet = 0.0
            if not hid and fresh.live != live:
                live = fresh.live
                yield f'event: live\ndata: {json.dumps({"text": live})}\n\n'
            if fresh.status not in agents.ACTIVE:
                done = agent_usage.with_builds([agents_seen.turn(viewer, fresh)])[0]
                yield f'event: done\ndata: {json.dumps(done)}\n\n'
                return
            quiet += TICK_S
            if quiet >= HEARTBEAT_S:
                yield ': still here\n\n'
                quiet = 0.0
            time.sleep(TICK_S)

    response = StreamingHttpResponse(events(), content_type='text/event-stream')
    response['Cache-Control'] = 'no-cache'
    response['X-Accel-Buffering'] = 'no'
    return response


@router.post('/turns/{turn_id}/cancel/')
def cancel_turn(request, turn_id: int):
    turn = turn_or_404(request, turn_id)
    agents.cancel(turn)
    return agents_seen.turn(request.user, AgentTurn.objects.get(pk=turn.pk))


@router.post('/turns/{turn_id}/retry/')
def retry_turn(request, turn_id: int):
    return sent_out(call(agents.retry, turn_or_404(request, turn_id), request.user))


@router.post('/turns/{turn_id}/steer/')
def steer_turn(request, turn_id: int, data: dict = Body(...)):
    return call(
        agents.steer, turn_or_404(request, turn_id), str(data.get('message') or ''), request.user
    )


@router.get('/turns/{turn_id}/changes/')
def turn_changes(request, turn_id: int, path: str):
    """One file's diff in a chat-built workstream's step: {patch, cut}; a patch too large to
    keep is '' with `cut`."""
    return call(workstream_chat.changes, turn_or_404(request, turn_id), path)


@router.post('/turns/{turn_id}/revert/', response={202: dict})
def revert_turn(request, turn_id: int):
    """Ask the project's box to undo a step's changes. The stream's `build.busy` is 'revert'
    until it has; the undo is then a new step, or `build.error` says why not."""
    call(workstream_chat.revert, turn_or_404(request, turn_id), request.user)
    return 202, {'queued': True}
