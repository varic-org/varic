"""What "use the project's sources" resolves to on the cloud plane — the adapter over the
policy both planes share.

ONE SWITCH, AND A PER-STEP CHOICE OF CONNECTIONS — a knowing departure from
`DEBUG_LANE_PLAN.md` §5/D4 and `OWNED_MCP_CLIENT_PLAN.md` D3's "no picker". A node
carries `cfg.use_project_sources`; when it is on, the step is offered
every source the PROJECT has, unless `cfg.sources_selected` names the connection ids it
may ask, in which case only those. Each offered server is still offered WHOLE — every
tool, no per-tool checkbox — and the model chooses which to ask. Every source stays the
shipped default on every seeded step (the seeds never write the selection key). The one
reader of the selection is `credentials_core.sources.selected_ids`, shared with the
desktop plane. A deselected connection is a choice, not a gap — never in `not_reached`,
never capping the confidence; a selected id that is not a connection of this project is
named as exactly that. Turning a connection off in Integrations is still how a human says
*don't use this anywhere*, and it bites at the resolver.

A CONFIG KEY, NEVER A CATALOG ROW. `tool_catalog.py` is byte-pinned across planes because it
governs the capabilities varic DECLARES; a third party's tools are declared at RUN TIME by
that third party, and this module adds nothing to that file.

ABSENT READS OFF; EVERY SHIPPED SEED SAYS ON (OWNED_MCP_CLIENT_PLAN D3). This paragraph
used to say "default off, and that is load-bearing: `respond` and `summarize` must not
begin reaching a customer's database because this shipped". That reasoning was overridden
knowingly: every `type: 'agent'` node in every shipped
seed, on both planes, carries `use_project_sources: 'true'`, so every run MAY
query the connected servers — a handshake and a `tools/list` per source per run, and up
to the call cap on a question that needed none of them. The accepted consequence shows up in
the reported budget. A human turns a step off on the node; an absent key still reads off,
so a node written by hand before the switch existed is unchanged.

THIN ON PURPOSE, and the twin of `orchestrator/workflow_sources.py`: Django `Connection`
rows → `credentials_core.resolve_sources` (which row is a source, why one is skipped) →
`llm_core.sources.build` (the one owned client) → `llm_core.sources.facts` (the brief and
the two honest fields). Everything that decides lives in those packages, so this file can
only ever be wrong about WHERE the rows come from.

ONE CLIENT, EVERY LOOP. Both cloud loops — the Anthropic SDK loop and the openai/google
tool-round loop — get the same `SourcesRuntime` from `for_step`; there is no other path
and no key that picks one (`test_no_vendor_mcp_client.py`, R336). Anthropic's server-side
connector was this file's default until 2026-09-12 (PR-5 of the plan) and is gone.
"""

from credentials_core.sources import guard, resolve_sources, selected_ids
from llm_core import sources as sources_mod
from llm_core.sources.facts import brief, with_facts

from . import debug_reply

#: The node config key. A plain bool inside the schemaless `config.cfg` blob — no
#: migration, no `SCHEMA_VERSION` bump, and nothing to backfill: absent reads as off.
USE_PROJECT_SOURCES = 'use_project_sources'


def wants_sources(config) -> bool:
    """Whether this node asked for the project's sources.

    Tolerant of the string forms a JSON blob and a form post produce ('true'/'1'), because
    the canvas round-trips cfg values as strings and a switch that only works when the
    value happens to be a real bool is a switch that silently does nothing."""
    raw = (config or {}).get(USE_PROJECT_SOURCES)
    if isinstance(raw, bool):
        return raw
    return str(raw or '').strip().lower() in ('true', '1', 'yes')


def _rows(project, workspace=None, consult_only=False, *, actor):
    """The connection rows `actor` may use there -- the project's own and its workspace's; with
    no project, the workspace's alone (`connection_scope.usable`) -- in the plain-dict shape
    the resolver reads. `actor` is the person behind the turn, or `connection_scope.SYSTEM`. `secret_config` is the decrypt-on-access view; an undecryptable row reads as `{}`
    there, so it is "no headers" here and never a crash. `consult_only`: only rows a turn can
    consult -- a source (`is_source`), or a database -- so no other row's secret is decrypted."""
    from credentials_core.sources import is_source
    from devtools.connection_scope import usable

    return [
        {
            'id': c.id,
            'name': c.name,
            'workspace_id': c.workspace_id,
            'integration': c.integration,
            'public_config': c.public_config,
            'enabled': c.enabled,
            'secret_config': c.secret_config,
        }
        for c in usable(actor, project, workspace).order_by('id')
        if not consult_only
        or c.integration == 'database'
        or is_source({'public_config': c.public_config, 'integration': c.integration})
    ]


def project_sources(project, selected=None, *, actor):
    """`(sources, not_reached)` — the shared resolver over this plane's rows, restricted
    to `selected` ids when the node named some. Nothing is dialled here; reachability is
    the runtime's fact and joins the list afterwards."""
    from devtools.local_box import on_this_computer, plane

    from .mcp_oauth.refresh import fresh

    rows = fresh(_rows(project, actor=actor), selected)
    sources, unreached = resolve_sources(rows, plane(), selected)
    sources, refused = guard(sources, private_ok=on_this_computer())
    return sources, [*unreached, *refused]


DIALLED = 'sources_dialled'


def for_step(ctx, project, tool_ids=(), *, actor):
    """`(runtime, unreached, brief)` — everything a step needs to use the project's
    sources, resolved, dialled and reported in one call.

      - `runtime`   — the dialled `SourcesRuntime` (the owned client); it emits `sources`
      - `unreached` — the RESOLVER's skips; the runtime's own drops are read off
                      `runtime.unreached()` on the way out
      - `brief`     — what the model is told it can ask, cannot ask and why, and can read
    """
    sources, unreached = project_sources(project, selected_ids(ctx.config), actor=actor)
    if dialled := sorted({int(s['id']) for s in sources if str(s.get('id', '')).isdigit()}):
        # Who may see this step, and every step after it, in the run (`workflow_seen`).
        ctx.emit({'kind': DIALLED, 'connection_ids': dialled})
    runtime = sources_mod.build(
        sources, sources_mod.caps(ctx.config), ctx.emit, not_reached=unreached
    )
    missed = [*unreached, *runtime.unreached()]
    # The repo is named only when the step actually HAS the tool to read it — telling a
    # step it can read code it cannot reach is the same error in the other direction.
    repo = (getattr(project, 'github_repo', '') or '') if 'read_file' in tool_ids else ''
    return (
        runtime,
        unreached,
        brief(
            runtime.offered(),
            missed,
            repo=repo,
            can_list='list_files' in tool_ids,
        ),
    )


def finish(ctx, runtime, unreached):
    """The one composer every cloud path returns through: `sources_used` on the trace,
    then the two fields the model is not the authority on (`with_facts` — the resolver's
    and the runtime's `not_reached[]` written over the reply's, the confidence clamp,
    reported), then this plane's reply composer. A step without the switch passes
    through `with_facts` with nothing to overwrite and `with_report` untouched; a stub
    (the model failed) passes through the same way, so a failed step still names the
    sources it never asked.

    `sources_used` is written only when a server was DIALLED — one still answering, or
    one that answered, took a call and dropped mid-step. A runtime whose every server
    failed its handshake has nothing to report, and a "0 calls" row would read as if it
    had asked."""

    def done(out):
        drops = []
        if runtime is not None:
            report = runtime.report()
            if runtime.names() or report['calls']:
                ctx.emit({'kind': 'sources_used', **report})
            drops = runtime.unreached()
        return debug_reply.with_report(with_facts(out, [*unreached, *drops], ctx.emit))

    return done
