"""Firing the "Varic Pointer" workflow when the extension accepts a Build.

The seam is the same one Slack uses (`tasks.process_slack_mention`): materialize the
project's defaults so a trigger fires even if nobody has opened the Workflows list yet,
then fire every ACTIVE definition whose trigger key matches. There is no trigger enum and
no allowlist — `_trigger_key` reads a free string out of the node's JSON config — so this
needed no migration.

FALLING BACK IS THE POINT, not a safety blanket. `fire(build)` returns the definitions it
fired; an empty list means the project has no active Pointer workflow (a customer may
deactivate or delete-guard-edit it), and the caller then runs the plain celery task. Both
paths end in the SAME `extension_arc.run_build`, so the workflow is a wrapper over the arc
and never a second implementation of it. That is what makes this reversible: deactivate
the definition row and Build goes back to exactly what it did before.
"""

import logging

from core import background

logger = logging.getLogger('varic.agentbuilder')

#: Marks the payload as coming from the extension, matching the `via` discriminator
#: convention the Slack lane uses (`tasks_slack.py` early-returns on a foreign `via`).
VIA = 'extension_build'


def payload_for(build) -> dict:
    """The trigger payload a Pointer graph binds against — `{{ start.build_id }}` and
    friends. Deliberately small: the packet itself is a row, not something to copy into
    every workflow run's spec snapshot."""
    route = (build.routes or [{}])[0] or {}
    site = (build.packet or {}).get('site') or {}
    return {
        'via': VIA,
        'build_id': build.build_id,
        'project_id': build.project_id,
        'route_path': route.get('path') or '',
        'route_id': route.get('route_id') or '',
        'origin': site.get('origin') or '',
    }


def fire(build) -> list:
    """Fire every active Pointer workflow for this build's project. Returns their ids.

    Never raises into the caller: a workflow layer that cannot start must not lose the
    build. The caller reads the empty list and runs the arc directly.
    """
    try:
        from .api_workflow_github import _trigger_key
        from .default_workflows import POINTER_TRIGGER, ensure_default_workflows
        from .models import WorkflowDefinition
        from .tasks import run_workflow_task

        ensure_default_workflows(build.project)
        trigger_payload = payload_for(build)
        fired = []
        for d in WorkflowDefinition.objects.filter(is_active=True, project_id=build.project_id):
            if _trigger_key(d) == POINTER_TRIGGER:
                background.submit(run_workflow_task, d.id, trigger_payload)
                fired.append(d.id)
        if fired:
            logger.info('extension build %s fired pointer workflow(s) %s', build.build_id, fired)
        return fired
    except Exception:
        # A broken workflow layer degrades to the arc, loudly in the log and silently for
        # the designer — whose Build still runs. The alternative is a 500 on submit.
        logger.exception(
            'extension build %s: could not fire a pointer workflow; falling back to the arc',
            getattr(build, 'build_id', '?'),
        )
        return []


def run_for(build):
    """The `WorkflowRun` this build fired, or None — the other half of `payload_for`.

    KEYED ON THE PAYLOAD, not on a new column. `payload_for` writes `build_id` into every
    Pointer run's `trigger_payload`, which is a durable, already-persisted link; adding a
    foreign key for it would be a migration to record something the row already says. The
    reader lives beside the writer so the key is spelled in exactly one module.

    NEWEST FIRST. A project with two active Pointer workflows fires both, and the poll can
    only carry one link — the most recent is the one a designer pressing Build just made.

    NONE IS A REAL ANSWER. With no active Pointer workflow, `_dispatch` falls back to the
    arc's own celery task and no run row is ever written. Never raises: this is called on a
    poll, and a workflow layer that cannot answer must not take the status with it.
    """
    try:
        from .models import WorkflowRun

        return (
            WorkflowRun.objects.filter(
                project_id=build.project_id,
                trigger_payload__via=VIA,
                trigger_payload__build_id=build.build_id,
            )
            .order_by('-created_at')
            .first()
        )
    except Exception:
        logger.exception(
            'extension build %s: could not look up its workflow run',
            getattr(build, 'build_id', '?'),
        )
        return None
