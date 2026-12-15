"""Linear's official remote MCP server.

`https://mcp.linear.app/mcp`, OAuth 2.1 with dynamic client registration, or a Linear API key
sent as `Authorization: Bearer` (https://linear.app/docs/mcp, read 2026-12-15). Its issue
operations live in `integrations/tracker/linear.py`.
"""

from .base import Preset

PRESET = Preset(
    id='linear',
    name='Linear',
    blurb='Tickets and projects from your Linear workspace.',
    url='https://mcp.linear.app/mcp',
    address_help='Use /mcp/readonly instead of /mcp for read-only access.',
    token_label='Linear API key',
    token_header='Authorization',
    token_prefix='Bearer ',
    token_help='Linear → Settings → Security & access → Personal API keys.',
    search='linear issues tickets projects',
    auth_modes=('oauth', 'token'),
)
