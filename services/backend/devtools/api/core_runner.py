"""The rulebook-scan trigger.

`api.py` re-exports everything defined here. Shared names are read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from .. import api


def _runs_on_box(project) -> bool:
    return project.workspace_id is not None and project.workspace.runs_on == 'box'


def _maybe_enqueue_rulebook_scan(project):
    """Queue the project's waiting rulebook scan (`rulebook_scan.queue`). Called on project
    create, when the rulebook is turned on, and on every credential or repository write.
    Never raises: those writes must succeed whatever happens here."""
    from .. import rulebook_scan

    try:
        rulebook_scan.queue(project)
    except Exception:
        api.logger.exception(
            '_maybe_enqueue_rulebook_scan failed for project %s', getattr(project, 'id', None)
        )
