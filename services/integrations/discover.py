"""One registry rule for the whole package: a connector is a FILE, never a list entry.

`database/registry.py` and `mcp/registry.py` both ask this for "every module in my package
exposing <ATTR> of <kind>". Discovery walks the package directory on every call — one
listdir plus imports the interpreter has already cached — so a module dropped in (or a test's
monkeypatched `__path__`) is seen the next time anyone asks, with no import-time snapshot to
go stale. Modules named `_*` (harnesses) and `test_*` are never imported.

A module that will not import is SKIPPED AND NAMED — one warning carrying the module and
the error — never fatal. One broken file (a syntax error, a driver imported at module
level on a machine without it) used to raise straight through `engine_ids()`, and with it
through the catalog both planes serve and through `live.py`'s engine lookup: every
database step, on every engine, failed as "database error: SyntaxError".
"""

import importlib
import logging
import pkgutil
import sys

log = logging.getLogger(__name__)


def discover(package: str, attr: str, kind: type) -> dict:
    """`{obj.id: obj}` for every `<package>.<module>.<attr>` that is a `kind`, sorted by id."""
    found = {}
    for info in pkgutil.iter_modules(sys.modules[package].__path__):
        if info.name.startswith(('_', 'test_')):
            continue
        name = f'{package}.{info.name}'
        try:
            module = importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001 — a SyntaxError is not an ImportError
            log.warning('%s skipped: it does not import (%s: %s)', name, type(exc).__name__, exc)
            continue
        obj = getattr(module, attr, None)
        if isinstance(obj, kind):
            found[obj.id] = obj
    return dict(sorted(found.items()))
