"""Whether a team agent has anywhere to run. (What its box is handed to spend -- a job token
on Varic's relay, never the key -- is `agents_login.for_box(work=...)`.)

A workspace with no box at all has nothing that would ever pick a turn up: a message is refused
by sentence, and a trigger's turn fails naming why so the agent's activity says it.
"""

from __future__ import annotations

from .models import WorkerHost

NO_BOX_YET = 'This workspace has no worker to run agents yet — add one in Workers.'


def no_box_at_all(ctx) -> bool:
    return (
        not ctx.runs_here
        and ctx.box is None
        and not WorkerHost.objects.filter(workspace=ctx.workspace, this_computer=False).exists()
    )
