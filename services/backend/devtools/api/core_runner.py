"""Rulebook-scan trigger and scan constants.

Lifted verbatim out of `api.py`, which re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

from .. import api
from ..models import ProjectRulebook


def _runs_on_box(project) -> bool:
    return project.workspace_id is not None and project.workspace.runs_on == 'box'


def _maybe_enqueue_rulebook_scan(project):
    """Codebase-rulebook M2 credential-gated trigger. Declarative: this only flips the
    rulebook's scan_state to 'pending' (the DESIRED signal). The runner claims it via /runner/next-scan/ and flips it to
    'scanning' itself — backend never moves it to 'scanning'.

    Fires on project create and credential write/revalidate.
    No-op unless: rulebook is enabled, the project has a ProjectRulebook, credentials are
    valid, and the scan isn't already in flight or done. Resetting 'failed'/'ready' is
    intentionally NOT done here — re-scan is a deliberate M3/M4 action; this hook only
    un-sticks the onboarding case (pending) once GitHub access becomes valid.

    Guarded so it can never raise out of its callers (project create/credential writes
    must succeed even if this fails)."""
    try:
        if not project.rulebook_enabled:
            return
        rb = ProjectRulebook.objects.filter(project=project).first()
        if rb is None:
            return
        if not api.scan_claimable(project):
            return
        # Only the onboarding/blocked-on-creds case. 'scanning' (in flight) and 'ready'
        # (done) are left alone; 'failed' is recovered by reclaim or an explicit re-scan.
        if rb.scan_state == 'pending':
            # Already the desired signal — clear any stale error and leave it for the runner.
            if rb.scan_error:
                rb.scan_error = ''
                rb.save(update_fields=['scan_error'])
    except Exception:
        api.logger.exception(
            '_maybe_enqueue_rulebook_scan failed for project %s', getattr(project, 'id', None)
        )


SCAN_MAX_ATTEMPTS = 5  # matches the reclaim ceiling (tasks.reclaim_stale_scans)


SCAN_MIN_RULES = 1  # reject-whole-scan threshold for garbage output
