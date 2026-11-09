"""Test server's background run (`devtools.endpoint_checks.execute`). Its argument is the
run's id and nothing else — the key stays encrypted on the row. Routed to its own `checks`
queue on hosted so a twenty-minute run never holds a workflow worker; re-exported from `tasks`
with its `name=` pinned (see that package's docstring)."""

from celery import shared_task

from credentials_core.serverprobe import TOTAL_BUDGET_S


@shared_task(
    name='devtools.tasks.run_endpoint_checks',
    # The run's own clock is `TOTAL_BUDGET_S`; these only catch a worker wedged past it.
    soft_time_limit=TOTAL_BUDGET_S + 90,
    time_limit=TOTAL_BUDGET_S + 150,
)
def run_endpoint_checks(run_id):
    from ..endpoint_checks import execute

    execute(run_id)


@shared_task(name='devtools.tasks.reap_endpoint_checks')
def reap_endpoint_checks():
    """Hosted's sweep (beat row 0160, every 10 min): a run whose worker died is failed and its
    key wiped, finished rows hold no key, day-old rows go. The desktop does this at boot."""
    from django.utils import timezone

    from ..endpoint_checks import reap

    reap(timezone.now())
