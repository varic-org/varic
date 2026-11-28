"""Where a unit of work runs: ONE answer for its box, its folder, whose slots it takes and whose
credentials it spends.

- With a project: the project's box and the project's repo, its keys then its workspace's
  (CONTRACT.md D3). A queued unit follows `project.box` at claim time, as it always has.
- With none (an agent with no project): the agent's own box ("Runs on"), else its workspace's
  default box, else -- on the desktop -- this computer; a scratch folder of its own on that
  box (`host_agent.agent_unit._workdir`); the workspace's keys alone. The unit is pinned to
  that box, and only a box whose agent says `projectless` is handed it (`host_work.claim`).

Nothing here assumes one repo per project: `folder` is the one place a unit's folder is
decided, so several repos change this module and not its callers.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from django.db.models.functions import Coalesce

from . import local_box
from .models import HostWork

#: What a box agent says it can do (H3 `caps`): run work that has no project.
PROJECTLESS = 'projectless'

#: The box a unit is routed to: the one it is pinned to, else its project's (`host_work.claim`).
ROUTED_BOX = Coalesce('pinned_to', 'project__box')


@dataclass(frozen=True)
class Context:
    workspace: object
    project: object
    box: object
    #: The agent, for work with no project: its tag decides whose team key it may spend.
    agent: object = None

    @property
    def runs_here(self) -> bool:
        """Whether the work runs on the machine this backend runs on ("This computer")."""
        return self.box is not None and self.box.this_computer


def of_project(project) -> Context:
    return Context(project.workspace, project, project.box)


def of_agent(agent) -> Context:
    if agent.project_id is not None:
        return of_project(agent.project)
    return Context(agent.workspace, None, agent.box or _workspace_box(agent.workspace), agent)


def of_workspace(workspace, box=None) -> Context:
    """Work with no project: on `box`, else the workspace's default box."""
    return Context(workspace, None, box or _workspace_box(workspace))


def of_work(work: HostWork) -> Context:
    if work.project_id is not None:
        project = work.project
        return Context(work.workspace or project.workspace, project, work.pinned_to or project.box)
    from .models import AgentTurn

    turn = AgentTurn.objects.filter(pk=(work.params or {}).get('turn_id')).first()
    return Context(work.workspace, None, work.pinned_to, turn.agent if turn else None)


def owner_of(work: HostWork):
    """The project the unit is for, else the agent it runs (a turn's, a job check's); None when
    that is gone."""
    from .models import AgentTrigger

    if work.project is not None:
        return work.project
    if job := (work.params or {}).get('job'):
        trigger = AgentTrigger.objects.select_related('agent').filter(pk=job).first()
        return trigger.agent if trigger else None
    return of_work(work).agent


def _workspace_box(workspace):
    if workspace.default_box_id is not None:
        return workspace.default_box
    return local_box.this_computer(workspace.id) if local_box.on_this_computer() else None


def folder(ctx: Context) -> str:
    """The folder the box is told to work in. '' = the box's own: a clone of the project's repo
    on a server, or, with no project, the agent's scratch folder there."""
    if ctx.project is not None and ctx.runs_here:
        return local_box.repo_path(ctx.project)
    if ctx.project is None and ctx.agent is not None and ctx.runs_here:
        return ctx.agent.workdir
    return ''


def workdir(project, data, agent=None) -> dict:
    path = data.get('workdir')
    if project is not None or path is None:
        return {}
    if not isinstance(path, str) or len(path) > 1024:
        raise ValueError('The working folder is a path.')
    path = path.strip()
    if agent is not None and path == agent.workdir:
        return {}
    if path and not (local_box.on_this_computer() and os.path.isabs(path) and os.path.isdir(path)):
        raise ValueError(f'There is no folder at {path} on this computer.')
    return {'workdir': os.path.realpath(path) if path else ''}


def enqueue(ctx: Context, *, kind: str, params: dict) -> HostWork:
    """Queue a unit of `kind` where `ctx` runs: project work on its project's box (and its
    rules, `host_work.enqueue`); work with no project pinned to the context's box."""
    from . import host_work

    if ctx.project is not None:
        return host_work.enqueue(ctx.project, kind=kind, params=params)
    return HostWork.objects.create(
        project=None, workspace=ctx.workspace, pinned_to=ctx.box, kind=kind, params=dict(params)
    )
