"""Late-bound view of `devtools.tasks`, for its split siblings.

`tasks.py` keeps the family's import surface and re-exports the siblings; the siblings
reach everything they need back through this view rather than importing it by value.

Two reasons, and the second is the one that costs:

1. `tasks` imports the siblings to re-export them (that import is also what REGISTERS
   the tasks with Celery), so a module-scope `from . import tasks` inside a sibling
   would be a hard cycle. The import here is deferred into `__getattr__`, which runs
   long after both modules have finished loading.

2. Importing a name by value freezes it at import time. No suite patches a name on
   `devtools.tasks` today — every seam the extraction suites reach for is on a SHARED
   module object instead (`devtools.cage.podman.subprocess.run`, `requests.post`), so
   those patches are seen by any import route. But the suites DO reach a name through
   the parent — `_tasks.purge_deleted_projects` in `test_projects_1.py` — and a
   name that is only re-exported is exactly the one a future `mock.patch(
   'devtools.tasks.X')` lands on unseen. The view therefore covers every name the module
   binds.

   (This paragraph named four more seams until 2026-09-20 — `twinstore.stage_artifact`,
   `_sink_twin_artifacts`, `_bound_dump_elements`, `_cage_capture`. All four went with the
   preview feature. The argument did not: it is about re-export vs view, not about which
   names happen to exist.)

Resolving through `__getattr__` on every access is exactly what a module-global load
did before the split, so behaviour is unchanged.
"""


class _TasksNamespace:
    __slots__ = ()

    def __repr__(self):
        return '<devtools.tasks namespace>'

    def __getattr__(self, name: str):
        from .. import tasks as _parent

        return getattr(_parent, name)


tasks = _TasksNamespace()
