"""Every queue a task is routed to must be consumed by a worker that actually runs.

WHY THIS FILE EXISTS. `devtools.tasks.setup_capture_task` was routed to a queue named
`setup` for three months. Nothing consumed it. A press of "Set up this project" wrote a
`running` row, published a message into redis, returned 200, and the person watched a
spinner over a queue with no reader until the lease expired twenty minutes later. The
settings file even SAID so in a comment -- "No worker consumes 'setup' today" -- which is
the shape of bug a comment cannot fix, because a comment is not a failing test.

So the rule is mechanical: read the routes out of `settings.py` and the `-Q` lists out of
BOTH compose files, and require that every routed queue has a reader in each. A task with
nowhere to run is caught at commit time instead of by a person pressing a button.

The dev file is held to the same rule since 2026-09-27: its worker ran bare, consumed only
`default`, and `reclaim_stale_work` never ran locally -- a box's lost unit sat `running`
forever on a laptop and failed by name on uat. Local dev must match what is deployed.

Run: python3 -m unittest discover -s infra/scripts/tests -p 'test_*.py'
"""

import ast
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SETTINGS = os.path.join(ROOT, 'services', 'backend', 'config', 'settings.py')
COMPOSES = [os.path.join(ROOT, n) for n in ('docker-compose.prod.yml', 'docker-compose.yml')]

#: `celery ... worker ... -Q a,b`. Matched on the compose command line rather than by loading
#: the YAML, so this has no dependency to install and reads the file a deploy actually uses.
_WORKER_Q = re.compile(r'celery\s+-A\s+config\s+worker\b[^\n]*?-Q\s+([A-Za-z0-9_,]+)')


def _settings_tree() -> ast.Module:
    with open(SETTINGS, encoding='utf-8') as fh:
        return ast.parse(fh.read(), filename=SETTINGS)


def _assigned(name: str):
    """The literal assigned to a module-level name in settings.py, or None.

    `ast`, not an import: importing Django settings needs a database, a broker and a secret
    key, none of which a commit-time gate should require.
    """
    for node in _settings_tree().body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == name:
                try:
                    return ast.literal_eval(node.value)
                except ValueError:
                    return None
    return None


def routed_queues() -> dict:
    """{queue: [task, ...]} from CELERY_TASK_ROUTES."""
    routes = _assigned('CELERY_TASK_ROUTES') or {}
    out = {}
    for task, spec in routes.items():
        queue = (spec or {}).get('queue')
        if queue:
            out.setdefault(queue, []).append(task)
    return out


def consumed_queues(compose: str) -> set:
    """What a worker names in its own `-Q`. `CELERY_TASK_DEFAULT_QUEUE` is
    deliberately NOT added here: it says where unrouted tasks land, not that anything reads
    them, and counting it would make this gate pass on a deployment with no worker at all."""
    with open(compose, encoding='utf-8') as fh:
        text = fh.read()
    found = set()
    for group in _WORKER_Q.findall(text):
        found.update(q for q in group.split(',') if q)
    return found


class TestCeleryQueues(unittest.TestCase):
    def test_the_route_table_is_still_readable(self):
        """If the walk stops finding routes, every other assertion here passes vacuously."""
        self.assertTrue(routed_queues(), 'no CELERY_TASK_ROUTES found — the parse has broken')
        for compose in COMPOSES:
            self.assertTrue(consumed_queues(compose), f'no celery worker -Q found in {compose}')

    def test_every_routed_queue_has_a_worker_that_consumes_it(self):
        for compose in COMPOSES:
            consumed = consumed_queues(compose)
            orphans = {q: sorted(t) for q, t in routed_queues().items() if q not in consumed}
            self.assertEqual(
                orphans,
                {},
                f'these tasks are routed to a queue no worker in {os.path.basename(compose)} '
                f'consumes, so pressing the thing that dispatches them does nothing: {orphans}',
            )


if __name__ == '__main__':
    unittest.main()
