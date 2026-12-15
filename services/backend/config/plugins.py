"""The plugin hook, backend half — the DEFINITION; a plugin lives in its own checkout.

A plugin is a Python package named `varic_plugin`, kept outside this tree, and meets core here
and nowhere else. `VARIC_PLUGIN_PATH` points at its checkout, whose `backend/` directory holds
that package:

    $VARIC_PLUGIN_PATH/backend/varic_plugin/__init__.py
    $VARIC_PLUGIN_PATH/backend/varic_plugin/apps.py   # a Django AppConfig, label `varic_plugin`
    $VARIC_PLUGIN_PATH/backend/varic_plugin/api.py    # `router`, a ninja Router mounted at /api/plugin

Rules, in the rulebook's words: optional behaviour is an ABSENT capability. With the variable
unset there is no app, no router, no import attempt and nothing in this tree knows the
difference. With it set and wrong, boot fails naming the path — a configured plugin that
silently did not load would be the worst of both.

Nothing else in this tree may import `varic_plugin`. Core code that needs to behave differently
asks this module (`loaded()`), never through an import that only resolves with a plugin.
"""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

ENV = 'VARIC_PLUGIN_PATH'
PACKAGE = 'varic_plugin'
APP_LABEL = 'varic_plugin'
ROUTER_PREFIX = '/plugin'


def path() -> Path | None:
    """The configured plugin checkout, or None. A set-but-empty value counts as unset."""
    raw = os.environ.get(ENV, '').strip()
    return Path(raw).expanduser() if raw else None


def loaded() -> bool:
    """Whether a plugin is configured. The one fact core code may branch on."""
    return path() is not None


def _backend_dir() -> Path | None:
    root = path()
    if root is None:
        return None
    backend = root / 'backend'
    if not (backend / PACKAGE / '__init__.py').is_file():
        from django.core.exceptions import ImproperlyConfigured

        raise ImproperlyConfigured(
            f'{ENV}={root} is set but {backend / PACKAGE}/__init__.py does not exist. '
            f'Unset {ENV} to run without a plugin.'
        )
    return backend


def installed_apps() -> list[str]:
    """What `INSTALLED_APPS` gains. Also puts the package on `sys.path`, once — settings are
    the first thing Django imports, so this is the earliest honest place to do it."""
    backend = _backend_dir()
    if backend is None:
        return []
    if str(backend) not in sys.path:
        sys.path.insert(0, str(backend))
    return [PACKAGE]


def router():
    """The ninja Router to mount at `/api/plugin`, or None. Imported lazily: `urls.py` runs
    after the app registry is ready, which is when the package's models may be touched."""
    if _backend_dir() is None:
        return None
    module = importlib.import_module(f'{PACKAGE}.api')
    return module.router
