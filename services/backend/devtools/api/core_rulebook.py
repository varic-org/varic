"""Rulebook scan-status labels and the commits-behind cache.

Lifted verbatim out of `api.py`, which re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

from .. import api, branch_truth, host_work, local_box, rulebook_scan
from ..credresolve import github_token_for
from ..models import HostWork

# ── Owner-facing codebase rulebook (M3 menu/editing + M4 rescan/staleness) ──────
# SessionAuth + owner-scoped via get_project_or_404 (same as credentials).
# Every rule mutation touches ONLY layer='user' rows, then re-renders the export cache
# (render_and_cache) so /runner/rulebook/ never serves stale bytes. The scanned layer is
# scan-owned and never mutated here. While scan_state=='scanning' the UI is read-only
# (mutations → 409).

# Short-lived cache for the commits-behind drift number, keyed by (project_id, base, head).
_rulebook_drift_cache: dict = {}


def _rulebook_runner_liveness(project) -> str:
    """'never' | 'stale' | 'idle' | 'live' -- can the project's worker run its scan?

    'never': the project has no worker, or its worker has never connected. 'live': the worker
    is connected and takes rulebook scans. 'idle': it is connected and takes none (its owner
    switched them off in Settings -> Workers). 'stale': it has connected and is away now.
    """
    box = project.box
    if box is None or box.last_seen_at is None:
        return 'never'
    if host_work.live_host_exists(project, HostWork.Kind.RULEBOOK_SCAN):
        return 'live'
    # A housekeeping kind asks only "is this worker here for this project".
    return 'idle' if host_work.live_host_exists(project, HostWork.Kind.CLONE) else 'stale'


def _rulebook_pending_stale(rb) -> bool:
    """SERVER-computed: a pending scan with no unit on the queue, which queueing again
    frees. One with a unit is waiting for its worker or its credentials: queueing again
    lands in the same wait, so the page must not offer it."""
    return rb is not None and rb.scan_state == 'pending' and not rulebook_scan.active(rb.project)


def _rulebook_scan_status_label(rb) -> str:
    """Owner-facing generation status. Driven by scan_state, worker liveness, and credential
    validity — in that order.

    Liveness comes BEFORE credentials deliberately. A project with no worker and no model key
    has two problems, and "Waiting for model access" names the one that would not help: fix
    the key and the scan still never runs."""
    from .. import readiness

    if rb is None:
        return ''
    state = rb.scan_state
    if state == 'pending':
        if not rb.project.rulebook_enabled:
            return rulebook_scan.TURNED_OFF
        # No AI chosen: nothing would scan whatever connects, so that is what it says.
        if refused := api._scan_refusal(rb.project):
            return refused
        liveness = _rulebook_runner_liveness(rb.project)
        if liveness == 'idle':
            return readiness.NOT_RUNNING_SCANS
        box = api._runs_on_box(rb.project)
        if liveness == 'never':
            return (
                'Queued. Starts when your worker is back.'
                if box
                else 'Nothing has connected to run this project yet'
            )
        if liveness == 'stale':
            return (
                'Your worker has not checked in recently'
                if box
                else 'The machine running this project has not checked in recently'
            )
        if api.scan_claimable(rb.project):
            # The claim's own answer: a sign-in that cannot run on a worker is named here.
            held = HostWork.objects.filter(
                project=rb.project, kind=HostWork.Kind.RULEBOOK_SCAN, state=HostWork.State.QUEUED
            ).first()
            return (held.reason if held and held.error_kind == 'no_credential' else '') or 'Queued'
        # Away from this computer the scan also clones: blame whichever is missing, named
        # by what the project's AI runs on, never a vendor it does not use.
        if (
            not local_box.runs_here(rb.project)
            and not api._credential_status_out(rb.project).github_valid
        ):
            return rulebook_scan.NEEDS_GITHUB
        return rulebook_scan.NEEDS_MODEL
    if state == 'scanning':
        return 'Generating codebase rulebook…'
    if state == 'ready':
        return 'Generation complete'
    if state == 'failed':
        err = (rb.scan_error or '').strip()
        return f'Generation failed: {err}' if err else 'Generation failed'
    return ''


def _commits_behind(project, rb) -> int | None:
    """M4 drift metric: how many commits the default branch HEAD is ahead of the
    rulebook's last_scan_commit. Best-effort — returns None (never raises) if there's no
    baseline, creds are invalid, or the GitHub call fails. Cached 5 min."""
    import time

    if rb is None or not rb.last_scan_commit:
        return None
    # The VALIDATED-ness requirement is gone with the column it was read off: the status
    # projection now costs a resolution plus a row fetch, and this runs on every rulebook
    # read. It bought nothing anyway — an unvalidated token that still works answers the
    # question, and one that does not comes back non-200 two lines down, which is already
    # the None path. Presence is the gate; GitHub is the validator.
    token = github_token_for(project)
    if token is None:
        return None
    if not project.github_repo or '/' not in project.github_repo:
        return None
    branch = branch_truth.of(project)
    if not branch:
        return None
    # A scan of a folder with uncommitted work is stamped `<sha>-dirty`
    # (`host_agent.scan_unit.local_baseline`): the commit it stood on is still what the
    # branch has moved past.
    scanned = rb.last_scan_commit.removesuffix('-dirty')
    cache_key = (project.id, scanned, branch)
    hit = _rulebook_drift_cache.get(cache_key)
    if hit and (time.time() - hit[0]) < 300:
        return hit[1]
    import requests

    try:
        resp = requests.get(
            f'https://api.github.com/repos/{project.github_repo}/compare/{scanned}...{branch}',
            headers={
                'Authorization': f'Bearer {token}',
                'Accept': 'application/vnd.github+json',
            },
            timeout=5,
        )
        if resp.status_code != 200:
            return None
        behind = int((resp.json() or {}).get('ahead_by', 0))
    except Exception:
        return None
    now_ts = time.time()
    # Bound the process-global cache: evict expired entries (TTL sweep) before inserting.
    if len(_rulebook_drift_cache) >= 512:
        for k in [k for k, v in _rulebook_drift_cache.items() if (now_ts - v[0]) >= 300]:
            del _rulebook_drift_cache[k]
    _rulebook_drift_cache[cache_key] = (now_ts, behind)
    return behind
