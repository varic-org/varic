"""CubeAPM's MCP server — part of the customer's own, self-hosted CubeAPM.

There is no hosted address: it runs on the CubeAPM server at `http://<host>:3140/mcp` and
takes no credential (https://docs.cubeapm.com/mcp-server, read 2026-12-16). Its 13 tools only
read: logs (LogsQL), metrics (PromQL) and traces, each with a `discover_*` tool for the
fields and labels a query can name. Such a server usually sits on a private network or VPN,
which only Varic running inside it — or a server whose operator allowlisted it (R797) —
can reach; `address_help` says so where the address is typed.
"""

from .base import Preset

PRESET = Preset(
    id='cubeapm',
    name='CubeAPM',
    blurb='Logs, metrics and traces from your own CubeAPM server.',
    url='',
    address_placeholder='http://cubeapm.internal:3140/mcp',
    address_help=(
        'Your CubeAPM server’s address, port 3140, path /mcp. On a private network or VPN, '
        'Varic must run inside it, or your admin adds its IP to the private network allowlist.'
    ),
    token_label='',
    token_header='',
    token_prefix='',
    token_help='',
    search='cubeapm apm logs metrics traces observability',
    auth_modes=('none',),
    guide=(
        'Run its discover_* tool before querying; logs take LogsQL, metrics PromQL, and every '
        'query needs a time range.'
    ),
)
