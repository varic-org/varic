"""Sentry's hosted MCP server.

`Authorization: Sentry-Bearer <token>` is what Sentry's docs prescribe for a user auth token;
plain `Bearer` is reserved for their OAuth flow, which a pasted token is not.
"""

from .base import Preset

PRESET = Preset(
    id='sentry',
    name='Sentry',
    blurb='Errors and issues from your Sentry projects.',
    url='https://mcp.sentry.dev/mcp',
    address_help='Add /your-org after /mcp to limit it to one organization.',
    token_label='Sentry auth token',
    token_header='Authorization',
    token_prefix='Sentry-Bearer ',
    token_help='Sentry → Account Settings → Personal Tokens. Needs org:read and project:read.',
    search='sentry errors issues',
    auth_modes=('oauth', 'token'),
)
