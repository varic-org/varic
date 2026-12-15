"""Atlassian's official remote MCP server (Jira, Confluence).

`https://mcp.atlassian.com/v2/mcp` is the endpoint Atlassian recommends
(https://github.com/atlassian/atlassian-mcp-server, read 2026-12-15); `/v1/sse` stops working
after 30 June 2026. Sign-in is OAuth on Atlassian's own page — the server takes no pasted
token, so the preset offers none. Jira's issue operations live in `integrations/tracker/jira.py`.
"""

from .base import Preset

PRESET = Preset(
    id='atlassian',
    name='Jira (Atlassian)',
    blurb='Jira tickets and Confluence pages from your Atlassian site.',
    url='https://mcp.atlassian.com/v2/mcp',
    address_help='Use the address as given; your site is chosen when you sign in.',
    token_label='Atlassian token',
    token_header='Authorization',
    token_prefix='Bearer ',
    token_help='Atlassian’s server signs in on Atlassian’s own page — use Sign in.',
    search='atlassian jira confluence issues tickets',
    auth_modes=('oauth',),
)
