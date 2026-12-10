"""The codebase-rulebook scan lifecycle (M2), runner-facing.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from datetime import timedelta

from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone

from core.dblock import xact_lock

from .. import api, branch_truth, local_box
from ..api import RunnerTokenAuth
from ..models import ProjectRulebook
from ..schemas import NextScanOut, RunnerRulebookOut, ScanHeartbeatIn, ScanResultIn

router = api.router


@router.get('/runner/rulebook/', auth=RunnerTokenAuth(), response=RunnerRulebookOut)
def runner_rulebook(request, response: HttpResponse):
    """Rendered CODEBASE_RULEBOOK.md export for the project tied to the runner token.
    Project is derived SOLELY from the token — no project_id param. Null-safe: a project
    with no rulebook (or no rules) returns an empty export so the runner writes nothing.
    The blob is served out-of-band (NOT on the claim payload, which holds an advisory lock)."""
    from ..rulebook import render_rulebook

    response['Cache-Control'] = 'no-store'
    rb = ProjectRulebook.objects.filter(project=request.auth.project).first()
    if rb is None:
        return RunnerRulebookOut()
    if rb.export_cache is not None and rb.export_hash:
        text, digest = rb.export_cache, rb.export_hash
    else:
        text, digest = render_rulebook(rb)
    return RunnerRulebookOut(
        export=text,
        export_hash=digest,
        scan_state=rb.scan_state,
        last_scan_commit=rb.last_scan_commit or '',
        responsive_profile=rb.responsive_profile,  # structured profile for the runner's idiom gate
    )


# ── Codebase-rulebook scan lifecycle (M2) ──────────────────────────────────────
# Reuses the lease/heartbeat/advisory-lock PATTERN from next_job but against the
# ProjectRulebook scan_* columns — NOT the Run/RunJob lifecycle, and NOT the run
# capacity lane (scans never count against GLOBAL_CAP). Distinct advisory lock key
# so a scan claim never serializes against a run claim (1_000_001) or capacity
# (2_000_001).
SCAN_CLAIM_LOCK_KEY = 3_000_001


SCAN_LEASE_MINUTES = 15


@router.get('/runner/next-scan/', response={200: NextScanOut, 204: None}, auth=RunnerTokenAuth())
def next_scan(request):
    """Claim a pending codebase-rulebook scan for the token's project (M2). Single-flight
    under an advisory lock: a pending scan with valid creds is leased (→ scanning) and its
    scan_id returned; an already-scanning rulebook with a live lease returns 204 (no double
    claim). Scans are OFF the run-capacity lane — GLOBAL_CAP/per-user limits are not touched."""
    import uuid as _uuid

    project = request.auth.project
    with transaction.atomic():
        # Per-project single-flight (plan §5/§8): the two-int form gives a per-project
        # lock namespace so claims on DIFFERENT projects never serialize on one lock.
        xact_lock(SCAN_CLAIM_LOCK_KEY, project.id)

        # A LOCAL project's folder is on its owner's machine. Its hosted twin is refused
        # outright: nothing that polls the cloud for it has the code, and the widened LOCAL
        # credential gate (github-only) would otherwise hand that runner a scan the moment
        # the owner toggles the rulebook on from the web app. Where the folder IS here
        # (`local_box.runs_here`) the runner polling is the one beside it, and it claims.
        local = project.execution_mode == project.ExecutionMode.LOCAL
        if local and not local_box.runs_here(project):
            return 204, None
        rb = ProjectRulebook.objects.select_for_update().filter(project=project).first()
        if rb is None or not project.rulebook_enabled:
            return 204, None
        # Credential gate (`scan_claimable`, the one rule every scan site reads).
        if not api.scan_claimable(project):
            return 204, None
        if rb.scan_state != 'pending':
            return 204, None

        now = timezone.now()
        rb.scan_state = 'scanning'
        rb.scan_id = _uuid.uuid4().hex
        rb.scan_started_at = now
        rb.scan_lease_expires_at = now + timedelta(minutes=SCAN_LEASE_MINUTES)
        rb.scan_heartbeat_at = now
        rb.scan_attempts = (rb.scan_attempts or 0) + 1
        rb.scan_error = ''
        rb.save(
            update_fields=[
                'scan_state',
                'scan_id',
                'scan_started_at',
                'scan_lease_expires_at',
                'scan_heartbeat_at',
                'scan_attempts',
                'scan_error',
            ]
        )
    return 200, NextScanOut(
        scan_id=rb.scan_id,
        project_id=project.id,
        github_repo=project.github_repo or '',
        default_branch=branch_truth.of(project),
        agent_models=api._scan_agent_models(project),
    )


@router.post(
    '/runner/scan-heartbeat/', response={200: None, 404: None, 409: None}, auth=RunnerTokenAuth()
)
def scan_heartbeat(request, data: ScanHeartbeatIn):
    """Liveness for an in-flight scan. Bumps scan_heartbeat_at + extends the lease.
    409 if the scan_id is stale (a reclaim already reassigned the scan)."""
    rb = ProjectRulebook.objects.filter(project=request.auth.project).first()
    if rb is None:
        return 404, None
    if rb.scan_state != 'scanning' or rb.scan_id != data.scan_id:
        return 409, None
    now = timezone.now()
    rb.scan_heartbeat_at = now
    rb.scan_lease_expires_at = now + timedelta(minutes=SCAN_LEASE_MINUTES)
    rb.save(update_fields=['scan_heartbeat_at', 'scan_lease_expires_at'])
    return 200, None


@router.post(
    '/runner/scan-result/', response={200: None, 404: None, 409: None}, auth=RunnerTokenAuth()
)
def scan_result(request, data: ScanResultIn):
    """Terminal write for a scan (M2). On success: write system_md from the scanner,
    set ready + last_scan_commit, and re-render the export cache. On failure: →
    failed, keep the prior system_md and export untouched.
    409 if the scan_id is stale (the in-flight scan was reclaimed/reassigned)."""
    from .rulebook import render_and_cache

    rb = ProjectRulebook.objects.filter(project=request.auth.project).first()
    if rb is None:
        return 404, None
    # Stale-scan guard: only the runner currently holding the in-flight scan_id may write.
    if rb.scan_state != 'scanning' or not data.scan_id or rb.scan_id != data.scan_id:
        return 409, None

    now = timezone.now()
    system_md_ok = data.ok and data.system_md.strip()

    if not system_md_ok:
        # Discard partial output; keep any prior system_md and export untouched.
        rb.scan_state = 'failed'
        rb.scan_error = (data.error or 'invalid system_md').strip()[:2000]
        rb.scan_lease_expires_at = None
        rb.scan_heartbeat_at = None
        rb.save(
            update_fields=['scan_state', 'scan_error', 'scan_lease_expires_at', 'scan_heartbeat_at']
        )
        return 200, None

    from ..responsive_profile import profile_from_scan

    with transaction.atomic():
        # Write system_md from the scanner and persist it.
        rb.system_md = data.system_md.strip()
        rb.last_scan_commit = (data.head_commit or '').strip() or rb.last_scan_commit
        rb.last_scanned_at = now
        rb.scan_state = 'ready'
        rb.scan_error = ''
        rb.scan_lease_expires_at = None
        rb.scan_heartbeat_at = None
        # Responsive idiom profile: parse the scanner's detected stack/mechanism/breakpoints/
        # confidence/evidence, apply the code-owned static map → responsive_method + in_scope,
        # persist. None when the scan carried no responsive detection (drops an unevidenced rule).
        rb.responsive_profile = profile_from_scan(rb.system_md)
        rb.save(
            update_fields=[
                'system_md',
                'last_scan_commit',
                'last_scanned_at',
                'scan_state',
                'scan_error',
                'scan_lease_expires_at',
                'scan_heartbeat_at',
                'responsive_profile',
            ]
        )
        render_and_cache(rb)
    # The scan is a model run too, and on a new project the first one.
    try:
        api._vouch_from_run(
            rb.project,
            ok=True,
            since=rb.scan_started_at,
            model=api._scan_agent_models(rb.project)['auditor'],
        )
    except Exception:
        api.logger.exception('credential stamp from scan failed for project %s', rb.project_id)
    return 200, None
