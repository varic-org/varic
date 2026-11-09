"""The premium seam, backend half — the DEFINITION; the provider lives in another repository.

Varic is open core. This repository is the whole product anyone can run; premium features
live in a private repository as a package named `varic_ee`, and the two meet here and
nowhere else. The private repository points `VARIC_EE_PATH` at its own checkout, whose
`backend/` directory holds that package:

    $VARIC_EE_PATH/backend/varic_ee/__init__.py
    $VARIC_EE_PATH/backend/varic_ee/apps.py      # a Django AppConfig, label `varic_ee`
    $VARIC_EE_PATH/backend/varic_ee/api.py       # `router`, a ninja Router mounted at /api/ee

Rules, in the rulebook's words: optional behaviour is an ABSENT capability. With the variable
unset there is no app, no router, no import attempt and nothing in this tree knows the
difference. With it set and wrong, boot fails naming the path — a configured edition that
silently ran as the community one would be the worst of both.

Nothing else in this tree may import `varic_ee`. Core code that needs to behave differently
asks the edition through this module (`edition()`), never through an import that only
resolves on one side.
"""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

ENV = 'VARIC_EE_PATH'
PACKAGE = 'varic_ee'
APP_LABEL = 'varic_ee'
ROUTER_PREFIX = '/ee'


def path() -> Path | None:
    """The configured private checkout, or None. A set-but-empty value counts as unset."""
    raw = os.environ.get(ENV, '').strip()
    return Path(raw).expanduser() if raw else None


def enabled() -> bool:
    return path() is not None


def edition() -> str:
    """`community` or `enterprise`. The one word core code may branch on."""
    return 'enterprise' if enabled() else 'community'


def _backend_dir() -> Path | None:
    root = path()
    if root is None:
        return None
    backend = root / 'backend'
    if not (backend / PACKAGE / '__init__.py').is_file():
        from django.core.exceptions import ImproperlyConfigured

        raise ImproperlyConfigured(
            f'{ENV}={root} is set but {backend / PACKAGE}/__init__.py does not exist. '
            f'Unset {ENV} to run the community edition.'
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
    """The ninja Router to mount at `/api/ee`, or None. Imported lazily: `urls.py` runs after
    the app registry is ready, which is when the package's models may be touched."""
    if _backend_dir() is None:
        return None
    module = importlib.import_module(f'{PACKAGE}.api')
    return module.router
