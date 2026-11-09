"""A workspace's first working box takes its projects onto its boxes, once.

`cutover(workspace_id)` is called from H1 when a box in that workspace checks in HEALTHY
(`api/host.py`). A box whose probe failed must not claim tickets it cannot run, so nothing but a
healthy check-in reaches here.

  * The flip is a conditional UPDATE (`runs_on='fleet'` → `'box'`). Two boxes checking in the
    same instant both try; the database lets exactly one row change, and only that caller goes
    on. Every other workspace is untouched -- the filter names this one.
  * Each cloud project's `RunnerToken` is rotated, so a runner someone started by hand with the
    revealed token stops; that is intended. The box fetches the current token per unit (H7).
  * A LOCAL project is not a box's: its token -- which the desktop's own runner holds -- is left
    exactly as it was.
  * A cloud project from before boxes has none; it is pointed at the workspace's default box so
    its tickets have somewhere to run.
"""

from __future__ import annotations

from django.db import transaction

from . import box_move
from .models import Project, RunnerToken, Workspace
from .models.runs.runner_token import generate_runner_token

RunsOn = Workspace.RunsOn


def _cloud_projects(workspace_id):
    return Project.objects.filter(workspace_id=workspace_id, deleted_at__isnull=True).exclude(
        execution_mode=Project.ExecutionMode.LOCAL
    )


def cutover(workspace_id) -> bool:
    """True when THIS call moved the workspace; False when it already ran on boxes (or is held)."""
    from . import api

    with transaction.atomic():
        won = Workspace.objects.filter(pk=workspace_id, runs_on=RunsOn.FLEET).update(
            runs_on=RunsOn.BOX
        )
        if not won:
            return False
        default_box = Workspace.objects.values_list('default_box_id', flat=True).get(
            pk=workspace_id
        )
        if default_box is not None:
            _cloud_projects(workspace_id).filter(box__isnull=True).update(box_id=default_box)
        for project in _cloud_projects(workspace_id):
            RunnerToken.objects.filter(project=project).update(token=generate_runner_token())
            box_move.ensure_code(project)
    api.logger.info('box cutover: workspace %s now runs on its boxes', workspace_id)
    return True
