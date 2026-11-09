"""Box token -> WorkerHost. The ONE place boxlink resolves a token.

It reuses `WorkerHostAuth` verbatim (timing-safe compare behind the `.isascii()` guard, the
coarsened `last_seen_at` stamp) so the channel and `/host/*` can never disagree about which
token opens which box. When tokens move to a stored hash, this is the function that changes.

`heal` is the other DB touch: a hello naming a project with no copy on the box queues one; and
`arrived` makes a box that says hello its workspace's default when that one is offline.

`enabled` is not checked here, same as `/host/*`: a disabled box authenticates and is TOLD it
is disabled (close 4403) rather than refused as though its token were wrong.
"""

from asgiref.sync import sync_to_async
from django.db import close_old_connections

from devtools.api.host import WorkerHostAuth


def box_for_token(token: str):
    try:
        return WorkerHostAuth().authenticate(None, token)
    finally:
        # A socket lives for hours; the lookup must not pin a DB connection for all of them.
        close_old_connections()


box = sync_to_async(box_for_token)


def _heal(box_id: int, project_ids: list) -> list:
    from devtools import box_move

    try:
        return box_move.heal(box_id, project_ids)
    finally:
        close_old_connections()


heal = sync_to_async(_heal)


def _arrived(box_id: int) -> None:
    from devtools import boxes

    try:
        boxes.box_arrived(box_id)
    finally:
        close_old_connections()


arrived = sync_to_async(_arrived)
