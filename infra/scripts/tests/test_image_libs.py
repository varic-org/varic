"""Every shared `services/*` package the backend imports must be COPYed into the backend image.

WHY THIS FILE EXISTS. `devtools/api/setup.py` imported `setup_core`; neither `Dockerfile` nor
`Dockerfile.prod` copied it. The import is inside the request path, so the container booted
clean, passed health checks, served every other route — and 500'd on `/setup/record/` alone.
Nothing noticed for as long as the feature has existed: `devtools_projectsetuprecipe` has zero
rows in production. A missing COPY is invisible to every other gate in this repo, because the
tests run from `services/` where the sibling package is right there on the path.

So the rule is mechanical: walk the backend's own modules, collect every top-level import of a
sibling `services/<pkg>` package, and require a COPY line for each in BOTH images. The next one
is caught at commit time instead of in production.

Run: python3 -m unittest discover -s infra/scripts/tests -p 'test_*.py'
"""

import ast
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SERVICES = os.path.join(ROOT, 'services')
BACKEND = os.path.join(SERVICES, 'backend')
IMAGES = ('Dockerfile', 'Dockerfile.prod')

# `host_agent` is imported by ONE backend module, inside a function, and only on the desktop
# profile (`BOX_RPC_TRANSPORT='inproc'`): there the backend runs from a checkout beside it, not
# from an image. Hosted never reaches the import, and the box agent is deliberately not in the
# hosted image. `core/tests/test_host_agent_single_import.py` holds the backend to that one
# module; this holds the exemption to it, so a second importer still needs a COPY line.
#
# `proc_core` is the same case, one file over: `config/gunicorn_desktop.py` is the gunicorn config
# the desktop app starts its own backend with (`-c config/gunicorn_desktop.py`), and its worker
# hooks end the model CLI a chat turn started (`proc_core.proctree`). No hosted image names that
# config, so the import is never reached there.
DESKTOP_ONLY = {
    'host_agent': {'services/backend/devtools/box_transport/inproc.py'},
    'proc_core': {'services/backend/config/gunicorn_desktop.py'},
}

_COPY = re.compile(r'^\s*COPY\s+services/([A-Za-z0-9_]+)\s+/app/', re.M)


def _shared_packages() -> set:
    """Sibling `services/*` dirs that are importable packages (the __init__.py marker, not the
    bare dir — a compose bind mount leaves empty ghost dirs behind)."""
    return {
        name
        for name in os.listdir(SERVICES)
        if os.path.isfile(os.path.join(SERVICES, name, '__init__.py'))
    }


def _backend_modules():
    """Backend .py files that SHIP AND RUN in the image. Test modules are excluded: they are
    copied by `COPY services/backend /app` but never executed there, so an import of a sibling
    package from a test says nothing about what the image needs."""
    for dirpath, dirnames, filenames in os.walk(BACKEND):
        dirnames[:] = [d for d in dirnames if d not in ('__pycache__', 'tests')]
        for name in filenames:
            if name.endswith('.py') and not name.startswith('test_'):
                yield os.path.join(dirpath, name)


def _imported_shared_packages() -> dict:
    """{package: [importing file, ...]} — every import of a sibling package, at module level or
    deferred inside a function. A deferred import still needs the package on disk."""
    shared = _shared_packages()
    found = {}
    for path in _backend_modules():
        with open(path, encoding='utf-8') as fh:
            tree = ast.parse(fh.read(), filename=path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                top = name.split('.')[0]
                if top in shared:
                    found.setdefault(top, []).append(os.path.relpath(path, ROOT))
    return found


def _copied(image: str) -> set:
    with open(os.path.join(BACKEND, image), encoding='utf-8') as fh:
        return set(_COPY.findall(fh.read()))


class TestImageLibs(unittest.TestCase):
    def test_every_services_package_the_backend_imports_is_copied(self):
        imported = _imported_shared_packages()
        self.assertTrue(imported, 'the import walk found nothing — it has stopped working')
        required = {p: f for p, f in imported.items() if not set(f) <= DESKTOP_ONLY.get(p, set())}
        for image in IMAGES:
            copied = _copied(image)
            missing = {p: sorted(set(f))[:3] for p, f in required.items() if p not in copied}
            self.assertEqual(
                missing,
                {},
                f'{image} does not COPY these packages the backend imports: {sorted(missing)}',
            )


if __name__ == '__main__':
    unittest.main()
