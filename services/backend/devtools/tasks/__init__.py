"""devtools' Celery tasks — the family's import surface.

Every name the original module bound is re-exported here, the definitions AND the
imports, so no call site changed and `autodiscover_tasks()` still finds one
`devtools.tasks` to import.

  - `tasks_rulebook`  — `scan_rulebook` and the scan-lease reclaim
  - `tasks_runs`      — expired-run requeue and the two-stage project purge
  - `tasks_extension` — the 24h unclaimed-extension-build reaper
  - `tasks_host_work` — the worker-box lease reclaim (`host_lost` / `no_host`)

THE ONE EDIT THAT IS NOT RELOCATION, and why it had to be. Celery names a task after
the module that DEFINES it, so a `@shared_task` that moves to `tasks_runs.py` is
registered as `devtools.tasks.runs.reap_expired_runs`. Nothing raises: the
app boots, `settings.CELERY_TASK_ROUTES` (keyed by the OLD names) stops matching, the
task lands on the `celery` queue no prod worker consumes, and the beat rows in
`django_celery_beat` — which name tasks by string — enqueue something that is no longer
there. So every moved task pins `name='devtools.tasks.<fn>'`, and the registry is
byte-identical before and after — proved by enumerating the Celery app's task names on
both sides, not by reading the diff.

That pin is the reason `refactor_guard` is not clean on this module: it reports the two
tasks whose bodies did not need routing as DECORATORS, and the other six as CHANGED,
because it can normalise away the `tasks.` requalification OR the decorator but not
both at once. Strip the `name=` pins in a scratch copy and the same run comes back
0 MISSING / 0 CHANGED / 0 DECORATORS with 12 REQUALIFIED — which is the proof that the
pin is the whole difference.

The siblings reach back through `tasks_ns.tasks`, never by value — see that module's
docstring.
"""

import hashlib  # noqa: F401  (re-exported: the original module bound it)
import json  # noqa: F401  (re-exported: the original module bound it)
import logging
import os  # noqa: F401  (re-exported: the original module bound it)
import random  # noqa: F401  (re-exported: the original module bound it)
import re  # noqa: F401  (re-exported: the original module bound it)
import shutil  # noqa: F401  (re-exported: the original module bound it)
import subprocess  # noqa: F401  (re-exported: the original module bound it)
import tempfile  # noqa: F401  (re-exported: the original module bound it)

from celery import shared_task  # noqa: F401  (re-exported: the original module bound it)
from django.db import (  # noqa: F401
    connection,  # noqa: F401  (re-exported: the original module bound it)
    transaction,  # noqa: F401  (re-exported: the original module bound it)
)
from django.utils import timezone  # noqa: F401  (re-exported: the original module bound it)

from .agents import (
    agent_slack_mention,  # noqa: F401  (re-exported: task, an earlier version enqueued it)
    agent_slack_message,  # noqa: F401  (re-exported: task, an earlier version enqueued it)
    drain_agent_events,  # noqa: F401  (re-exported: task, agents_inbox wakes with it)
    fire_agent_schedules,  # noqa: F401  (re-exported: task, beat row 0141 names it)
    post_agent_reply,  # noqa: F401  (re-exported: task, agents.settle enqueues it)
)
from .endpoint_checks import (
    reap_endpoint_checks,  # noqa: F401  (re-exported: task, beat row 0160 names it)
    run_endpoint_checks,  # noqa: F401  (re-exported: task, endpoint_checks.start submits it)
)
from .extension import (
    reap_stale_extension_builds,  # noqa: F401  (re-exported: task, beat row 0104 names it)
)
from .feedback import (
    forward_feedback,  # noqa: F401  (re-exported: task, submitted by api/feedback.py)
)
from .host_work import (
    reclaim_stale_work,  # noqa: F401  (re-exported: task, beat row 0126 names it)
)
from .rulebook import (
    reclaim_stale_scans,  # noqa: F401  (re-exported: task, called by test_rulebook_scan_claim)
    scan_rulebook,  # noqa: F401  (re-exported: imported by test_rulebook_scan_layers)
)
from .runs import (
    purge_deleted_projects,  # noqa: F401  (re-exported: task, imported by test_projects_1)
    reap_expired_runs,  # noqa: F401  (re-exported: task)
)
from .trackers import (
    fetch_issue_title,  # noqa: F401  (re-exported: task, submitted by trackers.py)
    issue_writeback,  # noqa: F401  (re-exported: task, submitted by trackers.py)
)

#: Bound HERE, after the sibling imports, and named EXPLICITLY rather than from
#: `__name__`: 'varic.devtools' is shared with api.py, three suites
#: assertLogs on it, and a sibling's own logger would not be a child of it. The
#: siblings reach it back through `tasks_ns.tasks` — every use is inside a function
#: body, so nothing reads it while this module is still half built.
logger = logging.getLogger('varic.devtools')
