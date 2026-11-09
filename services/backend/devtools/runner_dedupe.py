"""Dedupe helper for RunnerToken rows, shared by migration 0038 and its test.

Lives outside migrations so it can be unit-tested directly without invoking the
migration machinery.
"""


def dedupe_runner_tokens(RunnerToken):
    """For each project with >1 RunnerToken, keep the LOWEST id and delete the rest.

    Keep-lowest because the oldest token is the one most likely already written
    into a box's env file; deleting the newer duplicates avoids 401ing a live
    runner. Idempotent.

    `RunnerToken` is the model class (real or historical via apps.get_model).
    Returns the number of rows deleted.
    """
    from django.db.models import Count

    dup_project_ids = (
        RunnerToken.objects.values('project_id')
        .annotate(n=Count('id'))
        .filter(n__gt=1)
        .values_list('project_id', flat=True)
    )

    deleted = 0
    for project_id in dup_project_ids:
        ids = list(
            RunnerToken.objects.filter(project_id=project_id)
            .order_by('id')
            .values_list('id', flat=True)
        )
        stale_ids = ids[1:]  # keep lowest (ids[0])
        if stale_ids:
            deleted += RunnerToken.objects.filter(id__in=stale_ids).delete()[0]
    return deleted
