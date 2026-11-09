"""What box work says to a person when it waits, is abandoned or fails.

Split from `host_work.py`, which re-exports every name here: the sentences are read by the
routes, the status projections and the sweeper, and none of them is logic.
"""

from __future__ import annotations

from .models import HostWork

#: A box died mid-run. The workspace went with it, so there is nothing to resume -- and
#: saying that plainly is the entire point of the sweeper.
HOST_LOST = (
    'The machine running this setup stopped answering, so the run was abandoned. Nothing was '
    'saved. Starting it again is safe.'
)

#: Queued, and no box is listening. NOT a failure -- the row stays queued and a box coming
#: online tomorrow still picks it up. It is named so the page stops pretending to be busy.
NO_HOST = (
    'No worker is connected to this workspace right now, so this is waiting rather than running. '
    'Connect one and it starts on its own.'
)

#: D3, and the words matter. The refusal names the credential and where it goes, never an
#: environment variable and never another key that could have paid instead.
NO_CREDENTIAL = (
    'Neither this project nor its workspace has an Anthropic key, and varic will not spend '
    "another project's key. Add one to the project or the workspace and it starts on its own."
)


def team_offline(workspace: str) -> str:
    """Desktop work that would spend the hosted workspace's team key while it is out of reach."""
    return (
        f"Needs {workspace}'s team key — Varic can't reach your server right now. It starts on "
        "its own when you're back online."
    )


BOX_REMOVED = 'The worker this was for was removed, so it was not done.'


def box_gone(kind: str, box: str) -> str:
    """A move unit whose box was removed, switched off or given to another workspace."""
    if kind == HostWork.Kind.PURGE:
        return f'{box} was removed before it deleted its copy of the code, so varic could not.'
    return f'{box} was removed, so the code was not copied onto it.'


def box_offline(kind: str, box: str) -> str:
    """A move unit waiting on ITS box -- never "no box is connected", which is false when the
    project's new box is online."""
    if kind == HostWork.Kind.PURGE:
        return f'{box} is offline — its copy is removed when it reconnects.'
    return f'{box} is offline, so the copy starts when it reconnects.'


def clone_failed(work: HostWork, why: str) -> str:
    """The sentence for a box that could not copy the code: which repo, which box, and git's
    own reason -- the reason is the part a person can act on (a token without access, a
    branch that is gone)."""
    box = work.host.name if work.host_id else 'the worker'
    return f"Couldn't copy {work.project.github_repo} onto {box}: {why or 'git failed'}"
