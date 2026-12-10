"""Rulebook scan-status labels and the commits-behind cache.

Lifted verbatim out of `api.py`, which re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

from django.utils import timezone

from .. import api, branch_truth, host_demand, local_box
from ..credresolve import github_token_for
from ..models import RunnerToken

# ── Owner-facing codebase rulebook (M3 menu/editing + M4 rescan/staleness) ──────
# SessionAuth + owner-scoped via get_project_or_404 (same as credentials).
# Every rule mutation touches ONLY layer='user' rows, then re-renders the export cache
# (render_and_cache) so /runner/rulebook/ never serves stale bytes. Inferred rows are
# scan-owned and never mutated here. While scan_state=='scanning' the UI is read-only
# (mutations → 409).

# Short-lived cache for the commits-behind drift number, keyed by (project_id, base, head).
_rulebook_drift_cache: dict = {}


def _rulebook_runner_liveness(project) -> str:
    """'local' | 'never' | 'stale' | 'idle' | 'live' — can anything actually claim this
    project's scan?

    `/runner/next-scan/` is RunnerTokenAuth, so the RunnerToken row IS the claimant. No row
    (or a NULL last_seen_at) means no runner has ever authenticated for this project, which
    is a different sentence from one that checked in and went away — projects 45 and 47 on
    prod are the first case, and calling it "offline" would have been a lie about a runner
    that never existed. The freshness window is `_runner_offline_warning`'s, read from its
    one address; the import is deferred because `extension_builds` registers routes and
    must keep its place in api/__init__.py's import order.

    'local' is the third face of the same wedge: `next_scan` refuses a LOCAL project's hosted
    twin outright (204), so one whose owner toggles the rulebook on from the web app gets a
    row nothing will ever claim — with a perfectly live token. Reading that as 'Queued' would
    be the same lie in a different place. A project whose folder is on this computer
    (`local_box.runs_here`) is claimed by the runner beside it, so its token is the answer.

    'idle' is the fourth: the project's box has connected and is handed no scans
    (`host_demand.boxes_run_units`, the claim's own rule), and no runner holds the token. It
    is not 'never' -- something has connected -- and not 'live', because nothing will claim
    the scan; whether the box is online now changes none of that.
    """
    from .. import readiness
    from .extension_builds import RUNNER_OFFLINE_AFTER

    here = local_box.runs_here(project)
    if project.execution_mode == project.ExecutionMode.LOCAL and not here:
        return 'local'
    box = None if here else readiness.box_view(project)
    if not here and host_demand.boxes_run_units(project.workspace_id):
        # Boxes that are handed scans claim them, not a token-polling runner.
        if box is None or box['last_seen_at'] is None:
            return 'never'
        return 'live' if box['online'] or box['connecting'] else 'stale'
    if here:
        # The runner beside this backend, on the window its pane uses.
        if local_box.runner_seen_at(project) is None:
            return 'never'
        return 'live' if local_box.runner_live(project) else 'stale'
    # `next_scan` has no box gate: a runner started by hand with the project's token claims.
    token = RunnerToken.objects.filter(project=project).only('last_seen_at').first()
    seen = token.last_seen_at if token is not None else None
    if seen is not None and seen >= timezone.now() - RUNNER_OFFLINE_AFTER:
        return 'live'
    if box is not None and box['last_seen_at'] is not None and not box['connecting']:
        # Online or away, the box is not what the scan is waiting for. One still connecting
        # for the first time is: its first report is what puts the workspace on its boxes.
        return 'idle'
    return 'never' if seen is None else 'stale'


def _rulebook_pending_stale(rb) -> bool:
    """SERVER-computed: a pending scan that nothing can pick up AND that queueing again could
    free. The browser must never date the queue — it has no way to know what a runner is, let
    alone when one last called. Not 'idle': queueing again lands in the same wait, so the page
    must not offer it."""
    return (
        rb is not None
        and rb.scan_state == 'pending'
        and _rulebook_runner_liveness(rb.project) not in ('live', 'idle')
    )


def _rulebook_scan_status_label(rb) -> str:
    """Owner-facing generation status (mirrors _runner_status_label's shape). Driven by
    scan_state, runner liveness, and credential validity — in that order.

    Liveness comes BEFORE credentials deliberately. A project with no runner and no Anthropic
    key has two problems, and "Waiting for an AI provider" names the one that would not help:
    fix the key and the scan still never runs."""
    from .. import readiness

    if rb is None:
        return ''
    state = rb.scan_state
    if state == 'pending':
        if local_box.runs_here(rb.project) and not rb.project.rulebook_enabled:
            # `next_scan` hands out nothing for a project whose rulebook is off.
            return 'Turned off for this project'
        # No AI chosen: nothing would scan whatever connects, so that is what it says.
        if refused := api._scan_refusal(rb.project):
            return refused
        liveness = _rulebook_runner_liveness(rb.project)
        if liveness == 'local':
            return 'This project runs on your own machine — the cloud cannot scan it'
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
            return 'Queued'
        # Away from this computer the scan also clones: blame whichever is missing, named
        # by what the project's AI runs on, never a vendor it does not use.
        if (
            not local_box.runs_here(rb.project)
            and not api._credential_status_out(rb.project).github_valid
        ):
            return 'Waiting for GitHub access'
        return 'Waiting for model access'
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
    # A scan of a folder with uncommitted work is stamped `<sha>-dirty` (the runner's
    # `_scan_baseline`): the commit it stood on is still what the branch has moved past.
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
