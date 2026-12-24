"""`purge_deleted_projects` finishes the two-stage soft delete: revoke the secrets as soon
as the units report gone, then drop the row once the grace period is up. On the DEFAULT queue.

Re-exported from `tasks`; reaches back through `tasks_ns.tasks`.
"""

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .. import rules_file
from .ns import tasks


@shared_task(name='devtools.tasks.purge_deleted_projects')
def purge_deleted_projects():
    """Two-stage cleanup behind the soft delete (2026-08-13).

    `delete_project` marks the project and asks its active box units to stop; it waits for
    nothing. This task finishes the job, and the split into two stages is the whole point:

    **Stage 1 — revoke, as soon as no box unit is RUNNING for the project.** Credentials and
    integration connections (Slack/GitHub/database secrets) are destroyed here,
    NOT at purge time. A 30-day recovery window must not mean a
    30-day-old live GitHub token sitting in a project the user believes is gone. The order also
    matters in the other direction: revoking BEFORE the unit stops makes the still-running
    unit fail its credential fetch mid-work. So: ask it to stop, observe, then revoke.
    Restoring a project after this stage means re-entering credentials, which is the correct
    trade for not holding secrets.

    **Stage 2 — hard delete, after the grace period.** CASCADE then takes workstreams, conversations and host work. A project with a RUNNING unit is NEVER purged,
    however old: deleting the row would take the unit's cancel flag with it and leave the box
    running work for a project that no longer exists. It is logged and left for the next pass
    instead — refusing beats orphaning.
    """
    from agentbuilder.models import Connection
    from devtools.models import HostWork, Project, ProjectCredential

    now = timezone.now()
    cutoff = now - timezone.timedelta(days=settings.PROJECT_PURGE_GRACE_DAYS)
    deleted = Project.objects.filter(deleted_at__isnull=False)

    revoked = purged = blocked = 0
    for project in deleted:
        running = list(
            HostWork.objects.filter(project=project, state=HostWork.State.RUNNING).values_list(
                'id', flat=True
            )
        )

        # Stage 1: no box unit is running for it (or there never was one).
        if not running:
            creds = ProjectCredential.objects.filter(project=project).delete()[0]
            # Integration connections hold secrets too (a Slack bot token, a GitHub token,
            # database passwords). Deleting them also releases the Slack workspace binding.
            conns = Connection.objects.filter(project=project).delete()[0]
            if creds or conns:
                revoked += 1
                tasks.logger.info(
                    '[devtools] project %s (deleted): revoked %s credential(s), '
                    '%s connection(s) — no box unit running',
                    project.id,
                    creds,
                    conns,
                )

        # Stage 2: grace period elapsed AND nothing left running on a box.
        if project.deleted_at <= cutoff:
            if running:
                blocked += 1
                tasks.logger.warning(
                    '[devtools] project %s is past its purge window but box unit(s) %s are '
                    'still running — refusing to hard-delete while a box works on it.',
                    project.id,
                    ', '.join(str(i) for i in running),
                )
                continue
            pid = project.id
            # Agents still on it went with it when it was deleted (before the delete asked).
            project.agents.all().delete()
            project.delete()
            rules_file.remove(pid)
            purged += 1
            tasks.logger.info(
                '[devtools] project %s purged (grace period elapsed, no live units)', pid
            )

    if revoked or purged or blocked:
        tasks.logger.info(
            '[devtools] purge_deleted_projects: %s revoked, %s purged, %s blocked',
            revoked,
            purged,
            blocked,
        )
    return {'revoked': revoked, 'purged': purged, 'blocked': blocked}
