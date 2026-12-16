"""Every backend image must carry the SAME sibling packages.

`services/backend/Dockerfile{,.prod,.cage,.preview}` each COPY a set of sibling
packages next to the app (`llm_core`, `preview_core`, …) so they import as
top-level modules with no runtime path tricks. Nothing made the four lists agree.

They drifted, and the drift was invisible everywhere it could have been caught:
adding a sixth package to the dev Dockerfile in #603 left the other three with
five. Local dev, CI and preflight all run Python from the repo root, where every
`services/*` package is importable regardless — so every gate stayed green while
`main` could not boot in production. It surfaced only when a deploy ran
`manage.py migrate` on the box and Django failed to import `llm_core` at
`config/urls.py` import time. The deploy aborted before `up -d` (that ordering is
what kept the site up), but the repo had been undeployable for a day.

TWO PLACES REGISTER A SIBLING PACKAGE, and missing either one breaks a different
environment. The four Dockerfiles are production; `docker-compose.yml` bind-mounts
`./services/backend:/app` for hot reload, which SHADOWS everything the image copied
there — so dev needs its own `- ./services/<pkg>:/app/<pkg>` line per service, and a
package present in every image is still invisible to `docker compose up`. Both are
checked below, because on 2026-09-07 fixing only the images left the dev backend
dying with the identical ModuleNotFoundError.

EQUALITY IS NOT ENOUGH, and the second test below is why. On 2026-09-07 the
credential consolidation added `services/credentials_core/`, imported at module
level by `devtools/credresolve/facade.py`, and copied it into NONE of the four
images. All four still agreed with each other, so this file stayed green — and the
backend container died at import with `ModuleNotFoundError: No module named
'credentials_core'`. Agreement only catches drift BETWEEN images; it cannot see a
package every image is equally missing. So the second test asks the code what it
imports instead of asking the Dockerfiles what they agree on.

Equality, not containment, and across ALL of them: two of the three that lagged
were `.cage` and `.preview`, neither of which the failing deploy would have
reached — a containment check against prod alone would have declared the repo
fixed while two images were still short. If an image ever SHOULD be slimmer, this
test is the right place to say so out loud.
"""

import re
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
_BACKEND = _ROOT / 'services' / 'backend'
# Every backend image variant, discovered rather than listed: a new Dockerfile.<x>
# that nobody remembered to add here would otherwise be unguarded from birth.
_DOCKERFILES = sorted(p for p in _BACKEND.glob('Dockerfile*') if p.is_file())
# `COPY services/<pkg> /app/<pkg>` — the sibling-package form only. The single-file
# copies (requirements.txt, cli_versions.env) are deliberately not matched: they are
# not packages and the two images are allowed to differ on them.
_COPY_RE = re.compile(r'^COPY\s+services/([a-z0-9_]+)\s+/app/[a-z0-9_]+\s*$', re.M)


def _packages(path: Path) -> set:
    return set(_COPY_RE.findall(path.read_text()))


#: Sibling packages that live at `services/<name>` and are importable as top-level
#: modules. `backend` is the app itself; the rest are deployables, not libraries.
_NOT_LIBRARIES = {'backend', 'runner'}


def _sibling_packages() -> set:
    root = _ROOT / 'services'
    return {
        p.name
        for p in root.iterdir()
        if p.is_dir() and (p / '__init__.py').exists() and p.name not in _NOT_LIBRARIES
    }


_COMPOSE = _ROOT / 'docker-compose.yml'
#: `- ./services/<pkg>:/app/<pkg>` — the dev bind mount that shadows the image copy.
_MOUNT_RE = re.compile(r'^\s*-\s*\./services/([a-z0-9_]+):/app/[a-z0-9_]+\s*$', re.M)


def _mounted_per_service() -> dict:
    """{service: {packages it bind-mounts}} for every service that mounts any.

    Parsed rather than loaded with a YAML library: this repo ships no yaml dependency
    for the orchestrator's test env, and the shape being asserted is one literal line.
    """
    text = _COMPOSE.read_text()
    services, current = {}, None
    for line in text.splitlines():
        svc = re.match(r'^  ([a-z0-9-]+):\s*$', line)
        if svc:
            current = svc.group(1)
        hit = _MOUNT_RE.match(line)
        if hit and current:
            services.setdefault(current, set()).add(hit.group(1))
    return services


def _imported_siblings() -> dict:
    """{package: first backend file importing it} for every sibling the app imports.

    AST rather than regex: a package named in a docstring or a comment must not
    count, and `from credentials_core import X` and `import credentials_core` are
    the same fact. Only MODULE-level imports — a function-local import is a host
    hook by convention here and does not run at Django startup, which is the moment
    a missing COPY actually kills the container.
    """
    import ast

    siblings = _sibling_packages()
    found = {}
    for path in sorted(_BACKEND.rglob('*.py')):
        rel = path.relative_to(_BACKEND)
        if any(x in ('__pycache__', 'migrations') for x in rel.parts):
            continue
        if rel.name.startswith('test_') or rel.name == 'tests.py':
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except SyntaxError:
            continue
        for node in tree.body:
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split('.')[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split('.')[0]]
            for name in names:
                if name in siblings:
                    found.setdefault(name, rel.as_posix())
    return found


class ImageContractTests(unittest.TestCase):
    def test_the_dockerfiles_are_found_and_parse(self):
        # A rename, or a changed COPY form, would leave every assertion below true
        # of an empty set — which is the exact failure mode this test exists to
        # prevent, so it is checked rather than assumed.
        self.assertGreaterEqual(
            len(_DOCKERFILES), 2, f'expected several backend Dockerfiles, found {_DOCKERFILES}'
        )
        for path in _DOCKERFILES:
            self.assertTrue(
                _packages(path),
                f'parsed no sibling packages from {path.name} — the COPY form '
                'changed and this test now checks nothing',
            )

    def test_every_backend_image_copies_the_same_packages(self):
        found = {path.name: _packages(path) for path in _DOCKERFILES}
        expected = set().union(*found.values())
        short = {name: sorted(expected - pkgs) for name, pkgs in found.items() if expected - pkgs}
        self.assertEqual(
            short,
            {},
            'backend image(s) are missing sibling package(s) another image copies: '
            f'{short}. The process in that image fails to import them at Django '
            'startup, and every host-run gate stays green because services/* is on '
            'sys.path from the repo root. Add the COPY, or say here why this image '
            'is deliberately slimmer.',
        )

    def test_every_sibling_the_app_imports_is_copied_into_every_image(self):
        """Completeness, not agreement.

        This is the half that was missing when `credentials_core` shipped in no
        image at all. It asks the backend source what it imports at module level —
        which is exactly what Django resolves at startup — and requires each answer
        to be present in every image.
        """
        imported = _imported_siblings()
        self.assertTrue(
            imported,
            'parsed no sibling imports from the backend at all — the walk found '
            'nothing and every assertion here would pass over an empty set',
        )
        missing = {}
        for path in _DOCKERFILES:
            gap = sorted(set(imported) - _packages(path))
            if gap:
                missing[path.name] = gap
        self.assertEqual(
            missing,
            {},
            'backend image(s) do not copy a sibling package the app imports at module '
            f'level: {missing}. First importer of each: '
            f'{ {k: v for k, v in sorted(imported.items())} }. The container dies at '
            'Django startup with ModuleNotFoundError, and every host-run gate stays '
            'green because services/* is on sys.path from the repo root.',
        )

    def test_every_sibling_the_app_imports_is_mounted_in_dev(self):
        """The dev half. `./services/backend:/app` hides the image's copies, so a
        package can be in all four Dockerfiles and still missing from `up`."""
        imported = set(_imported_siblings())
        mounted = _mounted_per_service()
        self.assertTrue(
            mounted,
            'parsed no sibling bind mounts from docker-compose.yml — the mount form '
            'changed and this test now checks nothing',
        )
        missing = {svc: sorted(imported - pkgs) for svc, pkgs in mounted.items() if imported - pkgs}
        self.assertEqual(
            missing,
            {},
            'compose service(s) do not bind-mount a sibling package the app imports at '
            f'module level: {missing}. `./services/backend:/app` shadows the image copy, '
            'so the container dies at Django startup even when every Dockerfile is '
            'correct. Add the mount for each service that runs the backend image.',
        )


class HostedServersTest(unittest.TestCase):
    """The images that run the backend (dev and prod) carry MongoDB's MCP server where the backend
    is told to look (VARIC_HOSTED_*), outside /app so the dev bind mount cannot hide it: the
    committed lockfile, pure JS (no optional packages, no install scripts), checked against its pin
    at build. `.cage` runs no backend."""

    IMAGES = ('Dockerfile', 'Dockerfile.prod')

    def test_each_backend_image_installs_and_points_at_the_pinned_server(self):
        for name in self.IMAGES:
            src = (_BACKEND / name).read_text()
            with self.subTest(name):
                self.assertIn('FROM node:22-slim AS hosted-mongodb', src)
                self.assertIn(
                    'COPY infra/hosted/mongodb/package.json infra/hosted/mongodb/package-lock.json '
                    '/opt/varic/hosted/mongodb/',
                    src,
                )
                self.assertIn('npm ci --omit=optional --ignore-scripts', src)
                self.assertRegex(
                    src, r'dist/index\.js --version \\\s+\| grep -Fx "\$MONGODB_MCP_VERSION"'
                )
                self.assertIn(
                    'COPY --from=hosted-mongodb /opt/varic/hosted/mongodb /opt/varic/hosted/mongodb',
                    src,
                )
                self.assertIn('ENV VARIC_HOSTED_NODE=node\n', src)
                self.assertIn('ENV VARIC_HOSTED_MONGODB_DIR=/opt/varic/hosted/mongodb\n', src)


if __name__ == '__main__':
    unittest.main()
