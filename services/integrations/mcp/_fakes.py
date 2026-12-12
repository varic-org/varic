"""A fake MCP sign-in server, shaped like mcp.sentry.dev as it answered on 2026-12-11.

The 401's `WWW-Authenticate`, the protected-resource and authorization-server metadata, the
token answer (lower-case `bearer`, a `resource` echo, a refresh token). Shared by the protocol
tests here and the backend's store and refresh tests. `_`-prefixed so the preset scan skips it.
"""

import httpx

MCP = 'https://mcp.sentry.dev/mcp'
PRM_URL = 'https://mcp.sentry.dev/.well-known/oauth-protected-resource/mcp'
AS_URL = 'https://mcp.sentry.dev/.well-known/oauth-authorization-server'
CHALLENGE = f'Bearer realm="OAuth", resource_metadata="{PRM_URL}"'

PRM = {
    'resource': MCP,
    'authorization_servers': ['https://mcp.sentry.dev'],
    'bearer_methods_supported': ['header'],
}
AS_META = {
    'issuer': 'https://mcp.sentry.dev',
    'authorization_endpoint': 'https://mcp.sentry.dev/oauth/authorize',
    'token_endpoint': 'https://mcp.sentry.dev/oauth/token',
    'registration_endpoint': 'https://mcp.sentry.dev/oauth/register',
    'revocation_endpoint': 'https://mcp.sentry.dev/oauth/token',
    'response_types_supported': ['code'],
    'grant_types_supported': ['authorization_code', 'refresh_token'],
    'token_endpoint_auth_methods_supported': ['client_secret_basic', 'client_secret_post', 'none'],
    'code_challenge_methods_supported': ['S256'],
    'authorization_response_iss_parameter_supported': True,
}
TOKEN = {
    'access_token': 'acc-1',
    'token_type': 'bearer',
    'expires_in': 3600,
    'scope': 'org:read project:read',
    'refresh_token': 'ref-1',
    'resource': MCP,
}


class FakeAS:
    """Routes by URL; records every request so a test can read what was sent."""

    def __init__(self, routes):
        self.routes = routes
        self.seen = []

    def __call__(self, request):
        self.seen.append(request)
        handler = self.routes.get(str(request.url).split('?')[0])
        if handler is None:
            return httpx.Response(404)
        if callable(handler):
            return handler(request)
        status, body = handler
        return httpx.Response(status, json=body)

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self))

    def sent(self, url):
        return [r for r in self.seen if str(r.url).split('?')[0] == url]


def sentry_as(**extra):
    return FakeAS({PRM_URL: (200, PRM), AS_URL: (200, AS_META), **extra})
