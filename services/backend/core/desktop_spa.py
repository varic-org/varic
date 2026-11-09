"""The desktop profile serves the app's own interface: the built SPA, from the same origin
as the API. Routed only by `config/urls_desktop.py`; hosted serves the SPA from nginx and
never imports this.

Which dist, resolved on EVERY request (one small read): the UI cache's active bundle
(`<VARIC_UI_CACHE_DIR>/active.json` names a version under `ui/`) when that version is the
shell's own (`VARIC_SHELL_VERSION`), else `VARIC_FRONTEND_DIST`, else the dist beside the
code. A pointer that changes while the app runs is read by the next page load, with no
restart; a memo would serve the old answer.

`index.html` goes out with three globals ahead of the module bundle:

- `__VARIC_API_BASE__ = ''`: requests are same-origin, so the session and CSRF cookies ride
  along, and the UI knows it is inside the desktop app's stack (`runnerStatus.isDesktopStack`).
- `__VARIC_UI_VERSION__`: the active bundle's version, '' for the other two sources.
- `__VARIC_FIXED_USER__ = true`: the app signed this install's one user in and there is no
  sign-in form that could do it again, so the UI offers no "Log out".
"""

import json
import os
import re

from django.conf import settings
from django.http import FileResponse, HttpResponse, JsonResponse
from django.views.decorators.http import require_safe

# A version is a folder name under `<cache>/ui/` and is written into a <script>: one path
# segment of these characters and nothing else.
_VERSION = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+-]*')
_MARKER = '<script type="module"'


def _bundled_dist() -> str:
    services = os.path.dirname(str(settings.BASE_DIR))
    packaged = os.path.join(services, 'frontend', 'dist')
    if os.path.isdir(packaged):
        return packaged
    dev = os.path.join(os.path.dirname(services), 'apps', 'frontend', 'dist')
    return dev if os.path.isdir(dev) else packaged


def _active_version(cache_dir: str):
    try:
        with open(os.path.join(cache_dir, 'active.json')) as f:
            version = json.load(f).get('version')
    except (OSError, ValueError, AttributeError, RecursionError):  # deep nesting recurses
        return None
    return version if isinstance(version, str) and _VERSION.fullmatch(version) else None


def _resolve_active() -> tuple:
    """(dist dir, version). `version` is '' unless the cache's active bundle is served."""
    cache_dir = settings.VARIC_UI_CACHE_DIR
    if cache_dir:
        version = _active_version(cache_dir)
        # LOCK-STEP (R80; `apps/desktop/lib/ota.js::resolveActiveDist` is the same rule): a
        # cached bundle is served only when it is the version of the shell that started
        # this server. Any other one was built against another server's responses, and a
        # shell that names no version is served none.
        if version and version == getattr(settings, 'VARIC_SHELL_VERSION', ''):
            # INSIDE the cache: a `ui/<version>` that is a link to somewhere else would make
            # that somewhere the dist, and every file in it servable.
            bundles = os.path.realpath(os.path.join(cache_dir, 'ui'))
            candidate = os.path.realpath(os.path.join(bundles, version))
            if candidate.startswith(bundles + os.sep) and os.path.isdir(candidate):
                return candidate, version
    return settings.VARIC_FRONTEND_DIST or _bundled_dist(), ''


def _file_under(root: str, relative: str):
    """The real path of `relative` when it is a file INSIDE `root`, else None. Both sides
    are realpath'd and the prefix ends at a separator, so `..`, an absolute path, a sibling
    folder that merely starts with the same name and a symlink pointing out all miss."""
    root = os.path.realpath(root)
    try:
        candidate = os.path.realpath(os.path.join(root, relative))
    except ValueError:  # a NUL in the path
        return None
    if candidate.startswith(root + os.sep) and os.path.isfile(candidate):
        return candidate
    return None


def _not_found():
    return JsonResponse({'detail': 'Not found'}, status=404)


def _unavailable(why: str):
    # Plain text with none of the globals in it: the app's readiness probe looks for
    # `__VARIC_API_BASE__` in `/` and must not take this for the interface.
    return HttpResponse(
        f'The Varic interface is not built: {why}.',
        status=503,
        content_type='text/plain; charset=utf-8',
    )


def _index():
    dist, version = _resolve_active()
    found = _file_under(dist, 'index.html')  # the same guard as every other file served
    try:
        if found is None:
            raise FileNotFoundError
        with open(found, encoding='utf-8') as f:
            html = f.read()
    except (OSError, ValueError):  # ValueError: not UTF-8
        return _unavailable('there is no index.html in the frontend dist')
    inject = (
        "<script>window.__VARIC_API_BASE__='';"
        f"window.__VARIC_UI_VERSION__='{version}';"
        'window.__VARIC_FIXED_USER__=true;</script>'
    )
    at = html.find(_MARKER)
    if at == -1:
        at = html.find('</head>')
    if at == -1:
        # Nowhere to put the globals, and without them the UI calls another origin.
        return _unavailable('its index.html is not one this app can serve')
    html = html[:at] + inject + html[at:]
    response = HttpResponse(html)
    response['Cache-Control'] = 'no-store'
    return response


@require_safe
def asset(request, asset_path):
    """`/assets/*`: hash-named, so a name never changes meaning and the browser may keep it."""
    found = _file_under(os.path.join(_resolve_active()[0], 'assets'), asset_path)
    if found is None:
        return _not_found()
    response = FileResponse(open(found, 'rb'))  # noqa: SIM115 -- the response closes it
    response['Cache-Control'] = 'public, max-age=31536000, immutable'
    return response


@require_safe
def page(request, full_path=''):
    """Everything no other route claims: a real file in the dist (the favicon) as it is,
    anything else the SPA, whose router owns the path."""
    found = _file_under(_resolve_active()[0], full_path) if full_path else None
    if found is None or os.path.basename(found) == 'index.html':
        return _index()
    return FileResponse(open(found, 'rb'))  # noqa: SIM115 -- the response closes it


def handler404(request, exception):
    """What does not resolve here is under a prefix the SPA route stands aside for (`api/`,
    `admin/`, `ops/`, `static/`): the UI parses these as JSON, so never Django's HTML page."""
    return _not_found()
