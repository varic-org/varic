"""MCP sign-in (MCP authorization) on this backend — the provider over the pure protocol in
`integrations.mcp.oauth`.

  - `net.guarded()`   — the SSRF-guarded client every sign-in call goes through;
  - `store`           — the install-wide registration cache (`McpOAuthClient`);
  - `refresh.fresh()` — renew signed-in rows before a run offers them; both planes' source
                        adapters call it (`agent_sources.project_sources`,
                        `devtools.chat_sources.for_turn`).

What a signed-in row stores is `credentials_core.provenance.AUTH`/`OAUTH`; how it reaches the
wire is `credentials_core.sources`.
"""
