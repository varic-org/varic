"""The release this server is, as `GET /api/version/` says it.

ONE version for the server, its boxes and the desktop app, released together: the repo root's
`VERSION` file. The hosted image bakes it at `/app/VERSION` (Dockerfile.prod); a checkout and
the dev stack find it two levels up (`services/backend/../../VERSION`, the compose mount at
`/VERSION`); the packaged desktop app ships it the same two levels up from `py/backend`. A
missing or malformed file is a boot error (`check_version`, a system check) and the endpoint
answers 503 until it is fixed, never a 500.

`min_app_version` is derived, not a second file to remember: `<major>.<minor>.0`. A patch
release never breaks an older app of its own minor; a release that does is a minor (or major)
bump, and that bump alone moves the floor. The desktop app reads it with `version`; refusing
to run outside that range is the app's job, not this module's.

`shell_contract` is the desktop shell contract this server's UI is built for. It must equal
`SHELL_CONTRACT_VERSION` in `apps/desktop/main.js` (and so `release-ui.mjs`):
`infra/scripts/tests/test_contract_surface.py` holds the three equal. `runner_contract` is the
runner counter, `devtools.api.CONTRACT_VERSION`. There is no `api_contract`: nothing versions
the customer API apart from the release itself, so the field is null rather than a number that
never moves.

`extension_contract` is the Chrome extension API this server serves. One store-installed
extension talks to Varic Cloud and to self-hosted servers of many releases (R730), and it
refuses a server whose contract is older than its own `EXTENSION_CONTRACT`
(`apps/extension/src/server.ts`). Bump BOTH together when the extension's endpoints change in a
way an older server cannot serve; a server from before the field counts as 1.
"""

import re
from functools import cache
from pathlib import Path

from django.conf import settings
from django.core import checks

SHELL_CONTRACT_VERSION = 22
EXTENSION_CONTRACT = 1

#: `1.5`, `1.5.2`, `1.5.2-rc.1`, `1.5.2+build`: what `parse` accepts.
_SEMVER = re.compile(r'^(\d+)\.(\d+)(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$')


def version_path() -> Path:
    """Where this server's VERSION is: beside the backend, else two levels above it."""
    base = Path(settings.BASE_DIR)
    beside = base / 'VERSION'
    return beside if beside.is_file() else base.parent.parent / 'VERSION'


@cache
def version() -> str:
    """The release, read once. Raises (and is retried next call) while the file is missing
    or not a version."""
    text = version_path().read_text().strip()
    if parse(text) is None:
        raise ValueError(f'{version_path()} does not hold a version: {text[:40]!r}')
    return text


def parse(text: str) -> tuple | None:
    """A sort key for a semver-ish version, None when it is not one. A pre-release sorts
    before its release (`1.5.2-rc.1` < `1.5.2` < `1.5.3`), numeric parts numerically."""
    m = _SEMVER.match((text or '').strip())
    if not m:
        return None
    core = (int(m[1]), int(m[2]), int(m[3] or 0))
    if m[4] is None:
        return (*core, 1, ())
    pre = tuple((0, int(p), '') if p.isdigit() else (1, 0, p) for p in m[4].split('.'))
    return (*core, 0, pre)


def version_or_empty() -> str:
    """`version`, or '' while it cannot be read: the core.E001 check and a 503 say why."""
    try:
        return version()
    except (OSError, ValueError):
        return ''


def skew(reported: str, server: str) -> str:
    """How far a box's release is from its server's. `differs`: same minor, another patch or
    pre-release; `incompatible`: another minor or major, the bump a breaking release makes;
    `unknown`: either side names no version."""
    got, want = parse(reported), parse(server)
    if got is None or want is None:
        return 'unknown'
    if got == want:
        return 'match'
    return 'differs' if got[:2] == want[:2] else 'incompatible'


def min_app_version(release: str) -> str:
    major, minor = parse(release)[:2]
    return f'{major}.{minor}.0'


def facts() -> dict:
    from devtools.api import CONTRACT_VERSION

    release = version()
    return {
        'version': release,
        'min_app_version': min_app_version(release),
        'api_contract': None,
        'shell_contract': SHELL_CONTRACT_VERSION,
        'runner_contract': CONTRACT_VERSION,
        'extension_contract': EXTENSION_CONTRACT,
    }


@checks.register(checks.Tags.compatibility)
def check_version(app_configs=None, **kwargs):
    try:
        version()
    except (OSError, ValueError) as e:
        return [checks.Error(f'GET /api/version/ cannot answer: {e}', id='core.E001')]
    return []
