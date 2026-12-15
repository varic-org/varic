"""Run a builder-authored WorkflowDefinition through the generic engine.

Bridges the visual builder's node shapes (type + config.cfg) to NodeExecutors and
real connectors, then runs run_workflow. Nodes the engine can execute for real
(trigger, query→DB, classify→LLM, action→GitHub post_comment, gate) run; the rest
pass their input through as "not executable yet" so a mixed workflow still runs

end-to-end and the run record shows what's live.

Data flow: the builder doesn't capture {{ ref }} bindings, so we auto-bind each
node's `input` to its single predecessor's whole output. Linear/branch flows work;
fan-in (join) hands a converging node a dict keyed by predecessor node id; a step whose
resolved `input` is a list runs once per item.
"""

from devtools.connection_scope import visible
from devtools.credresolve import anthropic_key_for
from devtools.local_box import on_this_computer

# `rb.` READS AND RE-EXPORTS. Every import from here down that this file no longer calls
# itself is still reached THROUGH this module — by the executors' `rb.<name>` view, by
# the suite, or by both. ruff F401 strips each one the moment its last in-file caller
# moves out and the importer breaks at import time; the noqa is what holds them open.
from integrations.database import nodes as db_nodes

from . import shapes  # noqa: F401
from .agent_tools import (
    _TOOL_FILE_LIMIT,  # noqa: F401  (re-exported: read by the suite)
    MAX_TOOL_CALLS_PER_STEP,  # noqa: F401  (re-exported: read by the suite)
)
from .contracts import (  # noqa: F401
    NodeContext,
    NodeSpec,  # rb.NodeSpec: read in exec_gate/rb_loop CLASS BODIES, i.e. at import time
    resolve_binding,
)
from .exec_action import (
    ActionExec,  # noqa: E402  (re-exported: tests and the registry use run_builder.ActionExec)
)
from .exec_agent import (
    AgentExec,  # noqa: E402  (re-exported: tests and the registry use run_builder.AgentExec)
)
from .exec_classify import (
    ClassifyExec,  # noqa: E402  (re-exported: tests and the registry use run_builder.ClassifyExec)
)
from .exec_extension import (
    ExtensionNodeError,  # noqa: F401  (re-exported: the suite reaches it through here)
    QueueChangesExec,
    ReportBuildExec,
)
from .exec_gate import (
    GateExec,  # noqa: E402  (re-exported: tests and the registry use run_builder.GateExec)
)
from .exec_issue import CreateIssueExec
from .exec_launch import (  # noqa: E402  (re-exported: tests + the registry read these here)
    AwaitTicketsExec,
    LaunchRunExec,
)
from .exec_read import (
    ReadExec,  # noqa: E402  (re-exported: tests and the registry use run_builder.ReadExec)
)
from .findings import (  # noqa: F401
    _findings_from,
)

# Re-exported, unused here. Tests patch and import these THROUGH run_builder
# (e.g. patch('agentbuilder.run_builder._review_diff')), so they must stay bound on
# this module. ruff F401 strips them otherwise — that is what this block prevents.
from .helpers import (  # noqa: F401
    _as_dicts,
    _parse_delivery,
    _slack_body,
    _summarize,
)
from .integrations.db_live import DatabaseError, LiveDatabaseBackend
from .integrations.github import GitHubClient, GitHubConnector  # noqa: F401
from .llm import (  # noqa: F401
    _AGENT_DEFAULT_MODEL,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _AGENT_REVIEW_DEFAULT,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _CLASSIFY_MODEL,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _llm_classify,
    _llm_classify_items,
    _match_label,  # noqa: F401  (re-exported: the suite reaches it through this module)
    _parse_item_labels,
    _resolve_agent_model,
    _review_diff,
    _run_agent,
)
from .model_access import SUBSCRIPTION, ModelCall
from .models import Connection, NodeRun, WorkflowRun  # noqa: F401

# Lifted out of this module (2026-08-22 file-size paydown) and re-exported, so
# `agentbuilder.run_builder.<name>` stays the ONE address the executors' `rb.` reads,
# the suite's imports and the suite's patches all resolve on. ruff F401 would strip
# every one of these the moment its last in-file caller left, and every importer
# would break at once — that is what the noqa is holding open.
from .rb_gate import (  # noqa: F401
    _approve_reply_gate,
    _approve_review_gate,
    approve_definition_gate,
)
from .rb_github import (  # noqa: F401
    IDENTITY_CONNECTION,
    _bot_identity_token,
    _github_connector,
    _github_resolver,
    _posting_identity,
    _purpose,
)
from .rb_loop import LoopExec, _compute_loop_bodies, _run_body  # noqa: F401
from .rb_nodes import (  # noqa: F401
    _FILE_CAP,
    _PATCH_CAP,
    DestExec,
    PassthroughExec,
    QueryExec,
    TriggerExec,
    _NoopHandler,
)
from .rb_shapes import (  # noqa: F401
    _addressed_items,
    _classified_output,
    _declares_findings,
    _hydrate_named_rows,
    _skill_bodies,
    _skill_returns,
)
from .transforms import ConditionExec, TransformExec  # noqa: F401  (re-exported: parity suite)
from .workflow.executor import NodeFailure, approve_gate, run_workflow  # noqa: F401
from .workflow.gate import PauseSignal  # noqa: F401
from .workflow.state import topo_sort  # noqa: F401


def _anthropic_key(project):
    """The Anthropic key a builder run spends, or None.

    BEHAVIOUR CHANGE (Step 4): the precedence INVERTS here. This was the one path in the
    codebase that preferred `ProjectCredential` over the Integrations connection — GitHub
    preferred the connection wherever it looked at all — so the same two rows produced
    opposite winners depending on which secret you asked about. A project with a good key
    in Integrations and a stale one in Settings therefore had working GitHub and a
    workflow billing the wrong account. The connection is THE record, so it wins here too.

    No deployment key on any plane (R577): a key in this process's environment is the
    operator's and never pays for a project's workflow. A project with no key of its own is
    refused by name downstream (`model_access.NO_CREDENTIAL`).
    """
    return anthropic_key_for(project) or None


def _connection_resolver(project):
    """(connection_id) -> LiveDatabaseBackend, over the rows this project may spend. The
    cloud half of the seam `integrations.database.nodes` takes; the no-selection refusal is
    the shared executor's, and the sentences are `integrations.database.nodes`' so both
    planes fail alike.

    NO per-run cache: the backend is a config holder and every call opens its own
    connection, so a cache bought nothing and cost a turn-off made while the run was going
    — a later node kept spending the row (bughunter F4). One SELECT per node instead."""

    def resolve(cid):
        # `enabled=True`, and the REFUSAL is deliberate. This reads the row a node NAMED,
        # directly, so a turn-off is honoured here or nowhere — and a step that named a
        # connection the user has switched off must fail by name rather than quietly run
        # against a different database. A DatabaseError, which the executor turns into a
        # NodeFailure(kind='infra') — a sentence and a badge, not a DoesNotExist traceback.
        try:
            row_id = int(cid)
        except (TypeError, ValueError):
            raise DatabaseError(db_nodes.MISSING_OR_OFF)
        c = visible(project).filter(id=row_id, enabled=True).first()
        if c is None:
            raise DatabaseError(db_nodes.MISSING_OR_OFF)
        if c.integration != 'database':
            raise DatabaseError(db_nodes.NOT_A_DATABASE)
        return LiveDatabaseBackend(c.public_config, c.secret_config, private_ok=on_this_computer())

    return resolve


def _registry(project, bodies=None):
    conns = _connection_resolver(project)

    # cid given -> the same Connection lookup as before (identical behavior, ValueError and
    # all). cid None -> used to be a TypeError on int(None); now it falls back to the project's
    # own credential, or returns None when the project genuinely has no GitHub access.
    def github(cid=None, *, posts_a_review=False):
        return _github_connector(project, cid, posts_a_review=posts_a_review)

    reg = {
        'trigger': TriggerExec(),
        'query': QueryExec(conns),
        'llm': ClassifyExec(project),
        'agent': AgentExec(project, github),
        'read': ReadExec(project, github),
        'action': ActionExec(project, github),
        'dest': DestExec(conns),
        'gate': GateExec(project, github),
        'launch_run': LaunchRunExec(project),
        'create_issue': CreateIssueExec(project),
        # The extension's Build arc. TYPES, never ActionExec capabilities: an unknown
        # capability falls through to {'kind': 'skipped'} and a silently-skipped Build
        # is the worst failure here. `resolve_marks` is NOT here any more — it joined
        # the passthrough list below on 2026-08-27 (EVIDENCE_THROUGH_PLAN §2: the
        # coding agent resolves; the server-side resolver pass is deleted from the arc).
        'queue_changes': QueueChangesExec(project),
        'report_build': ReportBuildExec(project),
        'await_tickets': AwaitTicketsExec(project),
        # Deterministic primitives — no model, no credential, no network.
        'transform': TransformExec(),
        'condition': ConditionExec(),
    }
    passthrough = PassthroughExec()
    # `ask_questions` is RETIRED, not deleted from the registry (POINTER_REBUILD_PLAN
    # §5.1). Its step is gone, but a definition saved before today may still hold the node —
    # including a customer's `customized` copy, which the template resync deliberately skips.
    # An unregistered type fails the whole run; a passthrough lets those graphs keep running
    # with the node doing what it already did in production, which is nothing.
    # `ask_questions` (2026-08-25) and `resolve_marks` (2026-08-27) are RETIRED, not
    # deleted from the registry. Their steps are gone, but a definition saved before
    # those dates may still hold the nodes — including a customer's `customized` copy,
    # which the template resync deliberately skips. An unregistered type fails the whole
    # run; a passthrough lets those graphs keep running with the node doing what it now
    # does in production, which is nothing.
    for t in (
        'branch',
        'loop_end',
        'propose',
        'propose_comments',
        'propose_resets',
        'ask_questions',
        'resolve_marks',
    ):
        reg[t] = passthrough
    reg['loop'] = LoopExec(bodies or {}, reg)  # reg refs itself so the body can run any node
    return reg


def _translate(definition):
    raw = [n for n in definition.nodes if n.get('type') != '_meta']
    preds = {}
    for e in definition.edges:
        preds.setdefault(e['target'], []).append(e['source'])
    nodes = []
    for n in raw:
        cfg = dict((n.get('config') or {}).get('cfg') or {})
        # DEDUPED, and that is the whole point: `preds` is built per EDGE, but this rule is
        # about how many DISTINCT predecessors a node has. The comment-fix graph draws THREE
        # labelled edges (critical/major/minor) from one classify step into one launch_run,
        # so counting edges made len(p) == 3 and the single-predecessor bind was skipped —
        # while the executor's fan-in counts distinct predecessors and so failed its own
        # `> 1` test. The node fell between the two rules and was left with NO input at all.
        p = list(dict.fromkeys(preds.get(n['id']) or []))
        # Auto-bind input to the single predecessor's whole output — UNLESS the author
        # set an explicit `input` binding (e.g. a Slack lane's agent reading the thread
        # via '{{ start.text }}' instead of the classify verdict it sits behind). The
        # canvas never emits `input`, so existing/comment-fix graphs are unaffected.
        # ONE predecessor binds here, exactly as before. TWO OR MORE are left unbound for
        # the executor to fan in from live context — binding them here would name a
        # predecessor that may be SKIPPED, and a binding to a node with no context entry
        # raises BindingError and fails the whole run instead of leaving that lane out.
        # (KEEP IN LOCKSTEP with orchestrator/workflow_engine._translate.)
        if p and 'input' not in cfg and len(p) == 1:
            cfg['input'] = '{{ %s }}' % p[0]  # whole upstream output, type preserved
        nodes.append({'id': n['id'], 'type': n['type'], 'config': cfg})
    edges = [
        {'source': e['source'], 'target': e['target'], 'branch': e.get('branch')}
        for e in definition.edges
    ]
    return nodes, edges


def _on_a_subscription(project) -> bool:
    """Whether this run's steps go one at a time: a Claude subscription has two turns on
    this computer, so a wave's own steps would time each other out and leave none for a
    person's chat. `runs_here` first, so a hosted run resolves nothing it did not before."""
    from devtools import local_box

    return local_box.runs_here(project) and ModelCall(project).kind == SUBSCRIPTION


class ConcurrentRunRefused(RuntimeError):
    """A run for this definition is already EXECUTING against the same PR."""


def run_definition(definition, *, owner, project, trigger_payload=None):
    payload = dict(trigger_payload or {})
    # Re-entrancy guard. The UI disables ▶ Run while a run is live, but that is per-tab
    # state read from a listing that does not poll — a second tab, or the builder in
    # another window, happily fires again and the PR gets reviewed twice. The client
    # cannot own this; only the server sees every caller.
    #
    # Scoped to the same PR ON PURPOSE. A `pr.opened` workflow must stay free to review
    # two PRs that open together, so the target is part of the key, not just the
    # definition. Runs with no PR target (cron, Slack) are NOT guarded: refusing an
    # overlapping cron tick is a separate product decision, not this fix's to make.
    #
    # RUNNING only, never AWAITING_APPROVAL — a run parked at a gate is waiting on a
    # human, and blocking every future run until someone settles it would be a trap.
    target = payload.get('pr_number')
    if target is not None and definition is not None:
        if WorkflowRun.objects.filter(
            definition=definition,
            status=WorkflowRun.Status.RUNNING,
            trigger_payload__pr_number=target,
        ).exists():
            raise ConcurrentRunRefused(
                f'this workflow is already running against PR #{target}. '
                'Wait for it to finish — running it again would review the same PR twice.'
            )
    nodes, edges = _translate(definition)
    top_nodes, top_edges, bodies = _compute_loop_bodies(nodes, edges)
    for n in top_nodes:
        if n['type'] == 'trigger':
            n['config']['_payload'] = payload
    return run_workflow(
        owner=owner,
        project=project,
        nodes=top_nodes,
        edges=top_edges,
        node_registry=_registry(project, bodies),
        trigger_payload=payload,
        definition=definition,
        # Independent steps run together: the seeded review fans out to three lenses, and
        # walking them one at a time made the drawing parallel and the run serial.
        parallel=not _on_a_subscription(project),
    )
