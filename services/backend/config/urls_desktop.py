"""The desktop profile's routes: every hosted route, unchanged and first, then the app's own
interface (`core/desktop_spa.py`). `config.settings_desktop.ROOT_URLCONF` names this module;
hosted keeps `config.urls` and gains nothing.

The SPA route does not MATCH under the four prefixes the backend owns, rather than matching
and answering 404 itself: an unknown path there stays unresolved, so a missing trailing slash
is still redirected (`APPEND_SLASH` only acts on a path nothing matches) and nothing added
under those prefixes later can be shadowed.
"""

from django.urls import path, re_path

from core import desktop_spa

from .urls import urlpatterns as _hosted

BACKEND_PREFIXES = ('api', 'admin', 'ops', 'static')

urlpatterns = [
    *_hosted,
    path('assets/<path:asset_path>', desktop_spa.asset),
    re_path(rf'^(?!(?:{"|".join(BACKEND_PREFIXES)})(?:/|$))(?P<full_path>.*)$', desktop_spa.page),
]

handler404 = desktop_spa.handler404
