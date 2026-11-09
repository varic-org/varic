"""The codebase rulebook's two tasks-side pieces: rendering and lease reclaim.

`scan_rulebook` turns a scan's rule rows into the system-layer Markdown (sections as
H2, keys as H3); `reclaim_stale_scans` is the M2 lease reclaim that keeps a scanning
rulebook from wedging when the runner that claimed it dies. Neither ever touches the
user layer — the reclaim only moves `scan_state`.

Re-exported from `tasks`; reaches back through `tasks_ns.tasks`.
"""

from celery import shared_task
from django.db import transaction
from django.utils import timezone


def scan_rulebook(rules):
    """Build Markdown string from scan rules.

    Input: list of dicts with keys (section, key, body, evidence).
    Output: Markdown string with sections as H2 headings, keys as H3 sub-headings.
    """
    if not rules:
        return ''

    by_section = {}
    for rule in rules:
        section = rule.get('section', '').strip()
        if section:
            by_section.setdefault(section, []).append(rule)

    if not by_section:
        return ''

    parts = []
    for section in sorted(by_section):
        parts.append(f'\n## {section}\n')
        for rule in sorted(by_section[section], key=lambda r: r.get('key', '')):
            key = rule.get('key', '').strip()
            body = rule.get('body', '').strip()
            if key and body:
                parts.append(f'\n### {key}\n\n{body}\n')

    return ''.join(parts)


@shared_task(name='devtools.tasks.reclaim_stale_scans')
def reclaim_stale_scans():
    """Codebase-rulebook M2 lease reclaim. A scanning rulebook whose lease expired (runner
    crash/timeout) can never wedge: reset it to 'pending' so a healthy runner re-claims, or
    mark it 'failed' once attempts are exhausted. Mirrors reconcile_runner_failures /
    reap_expired_runs. Never touches user-layer rules — it only moves scan_state."""
    from devtools.models import ProjectRulebook

    SCAN_MAX_ATTEMPTS = 5  # keep in lockstep with api.SCAN_MAX_ATTEMPTS

    now = timezone.now()
    stale_ids = list(
        ProjectRulebook.objects.filter(
            scan_state='scanning',
            scan_lease_expires_at__lt=now,
        ).values_list('pk', flat=True)
    )
    for pk in stale_ids:
        # Lock each row so two overlapping beat ticks can't both reclaim the same scan.
        with transaction.atomic():
            try:
                rb = ProjectRulebook.objects.select_for_update().get(pk=pk)
            except ProjectRulebook.DoesNotExist:
                continue
            if (
                rb.scan_state != 'scanning'
                or rb.scan_lease_expires_at is None
                or rb.scan_lease_expires_at >= now
            ):
                continue
            rb.scan_id = None
            rb.scan_lease_expires_at = None
            rb.scan_heartbeat_at = None
            if (rb.scan_attempts or 0) >= SCAN_MAX_ATTEMPTS:
                rb.scan_state = 'failed'
                rb.scan_error = 'scan lease expired (max attempts reached)'
            else:
                rb.scan_state = 'pending'
                rb.scan_error = 'scan lease expired — re-queued'
            rb.save(
                update_fields=[
                    'scan_state',
                    'scan_id',
                    'scan_lease_expires_at',
                    'scan_heartbeat_at',
                    'scan_error',
                ]
            )
