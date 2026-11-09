"""Predefined system workflows that ship in EVERY project.

A "default" workflow (WorkflowDefinition.kind='default') is defined ONCE here in
code and lazily materialized per project by `ensure_default_workflows()` — called
from the workflow-list endpoint and the Slack webhook's project resolution. So every
existing and new project gets it with **no backfill migration**: the row is created
the first time the project is listed or a mention routes to it. It cannot be deleted
(the delete endpoint guards `kind='default'`), and it lands Active so it works the
moment Slack is connected.

FIVE defaults ship on cloud today, ALL ungated: "varic in Slack", "Review PR", "Fix PR
comments", the Pointer graph, and "Debug a report" — the last of which is CLOUD ONLY,
because the step it exists for reaches the project's own sources and that connector is
server-side (DEBUG_LANE_PLAN §6/D3). Local ships the other four minus the Pointer. Every project gets every one of them — "varic in
Slack" was gated on a Slack connection until 2026-09-02, which made the card
undiscoverable to exactly the people who had not set Slack up yet; see
DEFAULT_WORKFLOWS. The two PR graphs are the SAME node shapes the canvas templates
produce, fully configured so they run as shipped (manual.pr trigger + a PR number).

Materialization is get-or-create only — it never overwrites a row that already
exists, so a user's edits to their copy (e.g. removing the approval gate for
full-auto) are preserved. To roll an improved template out to existing projects,
use `python manage.py seed_slack_demo --resync` (or a one-off migration), not this
hot path. The ONE exception is per-node and provenance-checked: an agent step whose
cfg is byte-equal to something a seed SHIPPED — the current seed minus the sources
switch, or any variant pinned in `seed_legacy.py` — is upgraded to the current seed on
the next materialize (`_upgrade_seeded_agent_steps`), because a flip that only lands for
projects created after it is not shipped (DEBUG_LANE §16.10).

The graphs themselves are module-level data in LEAF siblings — `slack_seed`,
`default_workflows_pr_review`, `default_workflows_fix`, `debug_seed` — and every
one of their names is re-exported here, so `default_workflows.<name>` keeps
resolving for `seed_fix_demo`, `seed_slack_demo` and `test_seed_lockstep`. This
module is the registry and the materialization; the siblings are the graphs.
"""

import json
import logging

from django.utils import timezone

from .debug_seed import (  # noqa: F401  (re-exported: the suite reads these)
    _DEBUG_EDGES,
    _DEBUG_NODES,
    DEBUG_LANE_KEY,
    DEBUG_TRIGGER,
)
from .default_workflows_fix import (  # noqa: F401  (re-exported: seed_fix_demo, test_seed_lockstep)
    _FIX_CLASSIFY_INSTRUCTIONS,
    _FIX_EDGES,
    _FIX_NODES,
    _FIX_OBJECTIVE,
)
from .default_workflows_pointer import (  # noqa: F401  (re-exported: the suite reads these)
    _POINTER_EDGES,
    _POINTER_NODES,
    POINTER_KEY,
    POINTER_TRIGGER,
)
from .default_workflows_pr_review import (  # noqa: F401  (re-exported: test_seed_lockstep)
    _CHEAP,
    _GROUPING,
    _LENSES,
    _PIPELINE,
    _PR_REVIEW_EDGES,
    _PR_REVIEW_NODES,
)
from .seed_legacy import LEGACY_AGENT_CFGS, RETIRED_SEED_MODELS, retiered, tools_before
from .seed_legacy_graphs import LEGACY_EDGES, LEGACY_NODE_CONFIGS
from .slack_seed import (  # noqa: F401  (re-exported: seed_slack_demo, tests)
    _SLACK_EDGES,
    _SLACK_NODES,
    SLACK_MENTION_KEY,
)

PR_REVIEW_KEY = 'pr_review'
FIX_PR_COMMENTS_KEY = 'fix_pr_comments'

_log = logging.getLogger('varic.agentbuilder')

#: The node key every seeded agent step ships on (OWNED_MCP_CLIENT_PLAN D3). A literal
#: rather than an import: `agent_sources` pulls llm_core + credentials_core into the
#: workflow-list path, and `test_agent_sources` pins the two spellings together.
_USE_PROJECT_SOURCES = 'use_project_sources'

#: Keys a later seed ADDED to steps that were otherwise unchanged. A stored row predating
#: one of them differs from the current template by that key alone — and if that counted as
#: "edited", the step a customer never touched would be frozen forever on the old shape.
#: `use_project_sources` (R325 v2) was the first and was carved out by hand. `on_failure` is
#: the second, and it had to stop being a special case: without it the 2026-09-14 no-silence
#: fix would rewire an existing graph's EDGES while leaving its agent steps unable to follow
#: the new failure edge — a lane wired for a failure route that never routes.
#: The tradeoff is stated rather than hidden: a customer who deliberately DELETED one of
#: these keys is treated as unedited on that key and gets it back. Both are switches the
#: canvas does not expose, so nobody deletes them by hand; a customer who changes anything
#: ELSE still owns the step.
#: `sources_selected` (R380) is deliberately NOT here: no seed writes it. If a seed ever
#: does, the key must join this tuple on BOTH planes in the same change, or every
#: materialized row freezes on the old shape (seed_legacy.py:14-31 is the precedent).
_ADDITIVE_KEYS = (_USE_PROJECT_SOURCES, 'on_failure')


def _without_additive(cfg):
    """Every version of `cfg` reachable by dropping the additive keys — the current
    template, what it looked like before each of them was introduced, and each of those
    again before the additive TOOL ids joined its `tools` list (`seed_legacy` owns which
    ids those are, and the tie-break that choosing them costs)."""
    out = [dict(cfg)]
    for key in _ADDITIVE_KEYS:
        out += [{k: v for k, v in c.items() if k != key} for c in out]
    out += [c for c in map(tools_before, out) if c is not None]
    return [c for i, c in enumerate(out) if c not in out[:i]]


# The registry of predefined defaults. Add future system workflows here.
#
# EVERY default is ungated (2026-09-02). "varic in Slack" used to carry
# `requires: 'slack'` so a Slack-less project wasn't cluttered with a dormant card.
# That traded a little tidiness for the feature's DISCOVERABILITY, and the trade was
# wrong: the card only appeared once you had already connected Slack, so the workflow
# could never be what TELLS you the integration exists. It also hid the failure — a
# user whose install was being refused (the soft-delete squat fixed alongside this)
# saw neither an error nor a card, and had no surface left that mentioned Slack at all.
# A dormant card is inert: `slack.mention` only fires for a resolved Connection, so a
# project without one simply never triggers it.
DEFAULT_WORKFLOWS = [
    {
        'seed_key': SLACK_MENTION_KEY,
        'name': 'varic in Slack',
        'nodes': _SLACK_NODES,
        'edges': _SLACK_EDGES,
    },
    {
        'seed_key': PR_REVIEW_KEY,
        'name': 'Review PR',
        'nodes': _PR_REVIEW_NODES,
        'edges': _PR_REVIEW_EDGES,
    },
    {
        'seed_key': FIX_PR_COMMENTS_KEY,
        'name': 'Fix PR comments',
        'nodes': _FIX_NODES,
        'edges': _FIX_EDGES,
    },
    {
        'seed_key': POINTER_KEY,
        'name': 'Varic Pointer',
        'nodes': _POINTER_NODES,
        'edges': _POINTER_EDGES,
    },
    # CLOUD ONLY — deliberately not in the local roster (`orchestrator/workflow_seeds.py`).
    # The step this workflow exists for reaches the project's own sources, and that spine
    # is cloud-only because Anthropic's connector is server-side (DEBUG_LANE_PLAN §6/D3).
    # A local twin would be a card that can never do the thing it is for. The two rosters
    # were already asymmetric before this — local ships three defaults, cloud four.
    {
        'seed_key': DEBUG_LANE_KEY,
        'name': 'Debug a report',
        'nodes': _DEBUG_NODES,
        'edges': _DEBUG_EDGES,
    },
]


def _seed_agent_model():
    """The model a freshly materialized agent node names, or '' if it can't be resolved.

    WHY: run_builder's own PR-review default — the project default's best tier, a TIER
    token resolved per run against whatever AI the project selected — one source of
    truth, so a seeded node and a blank legacy node land on the same model. Lazy import: this
    module is imported from the workflow list endpoint, run_builder pulls in the
    catalog + engine, and a module-level import cycles."""
    try:
        from .run_builder import _AGENT_REVIEW_DEFAULT

        return _AGENT_REVIEW_DEFAULT
    except Exception:
        return ''


def _skill_ids_by_name(project, names):
    """{name: id} for the NAMED default skills this project holds, materializing them first.

    ONE query for every name, not one per node: the template names the skill each step
    wants, and a review panel names seven. A step is a reviewer because its skill declares
    `findings[]`, so the NAME is the seed instruction and the id is per project.

    An INT, not a string: the canvas compares `s.id === id`, so a '25' never matches
    skill 25 and the chip renders as "Skill #25" with no name.
    (KEEP IN LOCKSTEP with orchestrator/workflow_store_seed._skill_ids_by_name.)"""
    if not names:
        return {}
    try:
        from .default_skills import ensure_default_skills
        from .models import skills_for

        ensure_default_skills(project.workspace, project.owner, project)
        # Newest first, so of two rows with one name the OLDEST is the one left in the map.
        rows = skills_for(project).filter(name__in=list(names)).order_by('-id')
        return {name: int(sid) for name, sid in rows.values_list('name', 'id')}
    except Exception:  # noqa: BLE001 — best-effort seeding, never fatal
        return {}


def _fill(nodes, model, skill_ids):
    """`nodes` with every model-less agent node's cfg.model filled, `_seed_skill` resolved
    through `skill_ids` into an EMPTY cfg.skills, and the hint stripped. Pure.

    WHY the copying is careful: the template lists are module-level and shared by every
    project's materialization — mutating a node's cfg in place would rewrite the template
    itself. `_seed_skill` is stripped either way: it is a seeding instruction, not node
    config, and must never reach the canvas. Only an EMPTY selection is filled, so a
    resync of a row whose skills were chosen deliberately is left alone.
    (KEEP IN LOCKSTEP with orchestrator/workflow_store_seed._fill.)"""
    out = []
    for node in nodes:
        cfg = (node.get('config') or {}).get('cfg') or {}
        if node.get('type') == 'agent':
            new_cfg = dict(cfg)
            if model and not cfg.get('model'):
                new_cfg['model'] = model
            wanted = new_cfg.pop('_seed_skill', None)
            if wanted and skill_ids.get(wanted) and cfg.get('skills') in (None, '', '[]'):
                new_cfg['skills'] = json.dumps([skill_ids[wanted]])
            if new_cfg != cfg:
                node = {**node, 'config': {**(node.get('config') or {}), 'cfg': new_cfg}}
        out.append(node)
    return out


def _nodes_for_seed(nodes, project=None, *, seed_key=None):
    """`nodes` materialized for `project`: cfg.model and, where the TEMPLATE ASKED for one
    (`_seed_skill`), cfg.skills filled in. Returns the input unchanged when nothing resolves.

    WHY a skill is only filled where the template asked: the review rubric used to be
    seeded into any agent node with an EMPTY selection, and the Slack graph's
    `respond`/`summarize` nodes carry no `skills` key at all — so they matched, and an agent
    answering a question in a thread was handed the whole PR-review rubric as its brief. A
    model is a sensible default for every agent step; a rubric is not. The first fix keyed
    on `seed_key`, which also meant no OTHER default could ever ship a skill; `_seed_skill`
    already IS that gate. `seed_key` is no longer consulted and is kept only so both
    planes' signatures match their callers.
    (KEEP IN LOCKSTEP with orchestrator/workflow_store_seed._nodes_for_seed.)"""
    model = _seed_agent_model()
    if not model and project is None:
        return nodes
    names = {
        (n.get('config') or {}).get('cfg', {}).get('_seed_skill')
        for n in nodes
        if n.get('type') == 'agent'
    } - {None, ''}
    skill_ids = _skill_ids_by_name(project, names) if project is not None else {}
    return _fill(nodes, model, skill_ids)


def _cfg_of(node):
    return (node.get('config') or {}).get('cfg') or {}


#: What `_fill` WRITES at materialization time. A stored node and the raw template differ on
#: these for every project, so the cheap "is this node already current?" precheck ignores them
#: — and only a node that still differs after that is worth a DB read to judge properly.
_MATERIALIZED_KEYS = ('model', 'skills', '_seed_skill')


def _unfilled(cfg):
    return {k: v for k, v in cfg.items() if k not in _MATERIALIZED_KEYS}


def _comparable(config):
    """A node's `config` with the keys MATERIALIZATION writes stripped out.

    The graph pass compares a STORED node (model and rubric already filled in for this
    project) against a TEMPLATE pin (neither). Comparing them raw makes every agent node
    look edited, which is how a shape whose steps the seed has since renamed would never be
    recognised at all."""
    cfg = {
        k: v for k, v in ((config or {}).get('cfg') or {}).items() if k not in _MATERIALIZED_KEYS
    }
    return {**{k: v for k, v in (config or {}).items() if k != 'cfg'}, 'cfg': cfg}


def _upgrade_seeded_agent_steps(stored, seeded, legacy, materialize):
    """`stored` with every UNEDITED agent step brought up to the current seed — switch, tools,
    brief and canvas label together — plus the ids upgraded.

    THE PROVENANCE CHECK IS BYTE-EQUALITY WITH SOMETHING WE SHIPPED. `customized` is
    row-level and cannot say WHICH node a human touched, so each agent node is judged on
    its own: its cfg must equal the current seed minus the switch, OR one of the variants
    pinned in `seed_legacy.py` — each materialized for THIS project (model and skills
    filled) exactly as the seed itself is. Comparing against the current seed alone
    reached zero real `respond` rows, because that PR also rewrote the brief. Any other
    byte is the user's and the node is left alone — including a step a human turned OFF,
    whose `use_project_sources: ''` matches nothing we ever wrote.

    THE CANDIDATE TEST USED TO BE "the node has no sources key", which was right for one
    release and wrong for every one after it: the rows that PR upgraded all carry the key
    now, so the next seed change — `tools`, an output contract, a rewritten brief — would
    have reached none of them. It is now the general question, "does this node still differ
    from the seed on anything materialization does not write", which costs no query when
    the answer is no.
    (KEEP IN LOCKSTEP with orchestrator/workflow_store_seed._upgrade_seeded_agent_steps.)"""
    seeded_agents = {n['id']: n for n in seeded if n.get('type') == 'agent'}

    def candidate(n):
        tpl = seeded_agents.get(n.get('id'))
        return (
            n.get('type') == 'agent'
            and tpl is not None
            and (
                _unfilled(_cfg_of(n)) != _unfilled(_cfg_of(tpl))
                or _cfg_of(n).get('model') in RETIRED_SEED_MODELS
            )
        )

    if not any(candidate(n) for n in stored):
        return stored, []
    current = {n['id']: n for n in materialize(seeded) if n['id'] in seeded_agents}
    baselines = {nid: _without_additive(_cfg_of(n)) for nid, n in current.items()}
    variants = [
        {'id': nid, 'type': 'agent', 'config': {'cfg': dict(cfg)}}
        for nid, cfgs in legacy.items()
        if nid in seeded_agents
        for cfg in cfgs
    ]
    for n in materialize(variants):
        baselines[n['id']].append(_cfg_of(n))
    out, upgraded = [], []
    for n in stored:
        if candidate(n) and retiered(_cfg_of(n)) in baselines[n['id']]:
            n = {**n, 'config': current[n['id']]['config']}
            upgraded.append(n['id'])
        out.append(n)
    return out, upgraded


def _upgrade_seeded_graph(stored_nodes, stored_edges, seeded, seeded_edges, legacy, materialize):
    """(nodes, edges, rewired) — the GRAPH half of the in-place upgrade.

    A cfg pin cannot carry a change that ADDS OR REMOVES a node, and the acknowledgement
    is exactly that: a new step ahead of the classifier, on the one edge every lane passes
    through. So the wiring gets the same treatment the prose does.

    THE PROVENANCE CHECK IS THE EDGE LIST, because the edge list is what this rewrites. A
    human who moved one wire owns the graph; a row whose edges are byte-equal to a list we
    shipped has never been re-wired. Then every NON-AGENT node it holds must also be one we
    shipped — current seed or pinned variant — because those are the steps this pass
    replaces wholesale. Agent steps are deliberately exempt and carried across untouched:
    `_upgrade_seeded_agent_steps` judges each of them on its own right after this, and a
    step a human tuned must survive a re-wire.

    A node the seed no longer has is dropped only when its own config is one we shipped
    too, so a step someone re-purposed under a retired id stands the whole pass down rather
    than being deleted.

    `materialize` is called only AFTER the edge check passes — it reads the database, and
    the overwhelmingly common case is a row that was already re-wired (or never had these
    edges at all), which must cost nothing on every workflow-list request.
    (KEEP IN LOCKSTEP with orchestrator/workflow_store_seed._upgrade_seeded_graph.)"""
    was = list(stored_edges or [])
    shape = next((e for e in (legacy.get('edges') or []) if e == was), None)
    if shape is None:
        return stored_nodes, stored_edges, False
    stored_by_id = {n['id']: n for n in stored_nodes}
    # THE DELETION DIRECTION, and it has to be checked separately from the addition one.
    # Every node the matched shape declares must still be there. Without this a human who
    # DELETED a step got it silently restored by the re-wire — the graph pass would find
    # every node it recognised, add the ones the seed gained, and hand back a graph with
    # the deleted step in it. Removing a step is as much an edit as moving a wire.
    for nid in {x for e in shape for x in (e['source'], e['target'])}:
        if nid not in stored_by_id:
            return stored_nodes, stored_edges, False
    seeded_nodes = materialize(seeded)
    seeded_by_id = {n['id']: n for n in seeded_nodes}
    configs = legacy.get('configs') or {}

    def shipped(n):
        known = [_comparable(c) for c in configs.get(n.get('id'), [])]
        tpl = seeded_by_id.get(n.get('id'))
        if tpl is not None:
            known.append(_comparable(tpl.get('config') or {}))
        return _comparable(n.get('config') or {}) in known

    for n in stored_nodes:
        if (n.get('type') != 'agent' or n.get('id') not in seeded_by_id) and not shipped(n):
            return stored_nodes, stored_edges, False
    nodes = [
        stored_by_id[n['id']] if n.get('type') == 'agent' and n['id'] in stored_by_id else n
        for n in seeded_nodes
    ]
    return nodes, list(seeded_edges), True


def _prune_unbackable_details(nodes, edges):
    """`nodes` with `details_field` removed from any reply whose feeding step cannot produce
    it. Pure.

    THE TWO HALVES OF THE UPGRADE USE DIFFERENT PROVENANCE, and this is where that shows.
    The graph pass judges the WIRING and will hand a row the button-bearing reply; the cfg
    pass judges each agent step on its own and leaves a human-edited answerer exactly alone.
    A row can therefore end up with a reply advertising "Show technical details" above an
    answerer that declares no output contract — a button that can never be drawn, over an
    answer that has no second half.

    So take the safe half of the disagreement: the reply keeps the field only when the step
    feeding it still carries a rubric (an EMPTY `skills` means no declared shape, so no
    `technical` and no `detail`). Dropping the key costs a button; keeping it would promise
    one."""
    by_id = {n['id']: n for n in nodes}
    feeder = {e['target']: e['source'] for e in edges}
    out = []
    for n in nodes:
        cfg = _cfg_of(n)
        src = by_id.get(feeder.get(n.get('id')))
        if cfg.get('details_field') and src is not None and src.get('type') == 'agent':
            if not (_cfg_of(src).get('skills') or '').strip('[] '):
                pruned = {k: v for k, v in cfg.items() if k != 'details_field'}
                n = {**n, 'config': {**(n.get('config') or {}), 'cfg': pruned}}
        out.append(n)
    return out


def ensure_default_workflows(project, *, resync=False):
    """Materialize every predefined default workflow for `project` (idempotent).

    Get-or-create only: an existing row is left untouched so user edits survive —
    unless `resync=True` (the explicit "roll the improved template out" path), which
    overwrites nodes/edges/name but never flips the user's is_active. EVERY default
    materializes in EVERY project — the `requires`-gating that held "varic in Slack"
    back until Slack was connected is gone (2026-09-02); see DEFAULT_WORKFLOWS for
    why. Returns the list of default WorkflowDefinitions materialized for the project.

    The per-node upgrade (`_upgrade_seeded_agent_steps`) writes CONDITIONALLY, keyed on
    the `version` the row was read at: a human's PUT landing between the read and the
    write bumps `version` (and sets `customized`), so the write matches no row and the
    human's graph stands — the next materialize simply judges the new row. A lost update
    here would be the product silently undoing an edit someone just made.
    """
    from .models import WorkflowDefinition

    out = []
    for tpl in DEFAULT_WORKFLOWS:
        seed_nodes = _nodes_for_seed(tpl['nodes'], project, seed_key=tpl['seed_key'])
        d, created = WorkflowDefinition.objects.get_or_create(
            project=project,
            seed_key=tpl['seed_key'],
            kind=WorkflowDefinition.Kind.DEFAULT,
            defaults={
                'owner': project.owner,
                'name': tpl['name'],
                'nodes': seed_nodes,
                'edges': tpl['edges'],
                'is_active': True,
            },
        )
        if resync and not created and not d.customized:
            # only overwrite un-edited copies — a user's changes are never clobbered
            d.name, d.nodes, d.edges = tpl['name'], seed_nodes, tpl['edges']
            d.save(update_fields=['name', 'nodes', 'edges'])
        elif not created:
            nodes, edges, rewired = _upgrade_seeded_graph(
                d.nodes or [],
                d.edges or [],
                tpl['nodes'],
                tpl['edges'],
                {
                    'edges': LEGACY_EDGES.get(tpl['seed_key'], []),
                    'configs': LEGACY_NODE_CONFIGS.get(tpl['seed_key'], {}),
                },
                lambda ns: _nodes_for_seed(ns, project),
            )
            nodes, upgraded = _upgrade_seeded_agent_steps(
                nodes,
                tpl['nodes'],
                LEGACY_AGENT_CFGS.get(tpl['seed_key'], {}),
                lambda ns: _nodes_for_seed(ns, project),
            )
            if rewired:
                nodes = _prune_unbackable_details(nodes, edges)
            if rewired or upgraded:
                now = timezone.now()
                won = WorkflowDefinition.objects.filter(pk=d.pk, version=d.version).update(
                    nodes=nodes, edges=edges, updated_at=now
                )
                if won:
                    d.nodes, d.edges, d.updated_at = nodes, edges, now
                    _log.info(
                        'seeded default brought up to the current template: '
                        'project=%s seed=%s nodes=%s rewired=%s',
                        project.id,
                        tpl['seed_key'],
                        upgraded,
                        rewired,
                    )
        out.append(d)
    return out
