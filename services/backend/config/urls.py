import logging

from django.contrib import admin
from django.http import HttpResponse
from django.urls import path
from ninja import NinjaAPI

from agentbuilder.api_workflow import router as workflow_router
from core import release
from devtools.api import router as devtools_router
from devtools.api.agents import router as agents_router
from devtools.branch_naming import InvalidTemplateError
from devtools.schemas import VersionOut
from opsconsole.api import router as ops_router

from . import ee

log = logging.getLogger('varic.devtools')

api = NinjaAPI(title='varic API', version='1.0.0')
api.add_router('/devtools', devtools_router, tags=['DevTools'])
api.add_router('/agent/workflow', workflow_router, tags=['Workflow'])
api.add_router('/agents', agents_router, tags=['Agents'])

# The premium edition's routes, under /api/ee, only when VARIC_EE_PATH names a private
# checkout (config/ee.py). None is the community edition and adds nothing.
_ee_router = ee.router()
if _ee_router is not None:
    api.add_router(ee.ROUTER_PREFIX, _ee_router, tags=['Enterprise'])


# Here, not in a devtools/api module (rulebook §API): the path is `/api/version/`, at the root
# of this API, and every devtools route sits under `/api/devtools/`.
@api.api_operation(
    ['GET', 'HEAD', 'OPTIONS'],
    '/version/',
    auth=None,
    response={200: VersionOut, 503: dict},
    tags=['Version'],
)
def server_version(request, response: HttpResponse):
    """The release this server is, for anyone: the desktop app asks before it signs in. The
    same for every caller, so it carries no cookie (`config.middleware.Cookieless`) and any
    cache may keep it a minute. A missing or malformed VERSION is 503, never cached; the
    `core.E001` system check has already said so at boot."""
    try:
        facts = release.facts()
    except (OSError, ValueError):
        # The reason names a path on this server: the log gets it, an anonymous caller not.
        log.exception('GET /api/version/: no readable VERSION')
        response['Cache-Control'] = 'no-store'
        return 503, {'detail': 'Version unavailable'}
    response['Cache-Control'] = 'public, max-age=60'
    return facts


@api.exception_handler(InvalidTemplateError)
def _invalid_naming_template(request, exc: InvalidTemplateError):
    """A refused `branch_template` / `pr_title_template`, addressed to the INPUT that caused
    it. Ninja's default `HttpError` body is `{"detail": …}` and has nowhere to say which of
    the two fields is wrong, so the settings pane could only ever show a page-level error
    and let the user guess. Handled here rather than in the endpoint because both the PATCH
    and the naming-preview dry-run raise the same exception, and a second copy of this
    mapping is a second chance for them to word it differently."""
    return api.create_response(request, {'detail': str(exc), 'field': exc.field}, status=422)


# Separate Ninja instance: the ops console is a distinct, staff-only namespace.
# It must never share auth or routing with the customer API. Mounted at /ops/.
ops_api = NinjaAPI(title='varic Ops Console', version='1.0.0', urls_namespace='ops')
ops_api.add_router('', ops_router, tags=['Ops'])

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', api.urls),
    path('ops/', ops_api.urls),
]
