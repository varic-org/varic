"""Predefined system workflows that ship in EVERY project.

A "default" workflow (WorkflowDefinition.kind='default') is defined ONCE here in code and
lazily materialized per project by `ensure_default_workflows()`, called from the
workflow-list endpoint. So every existing and new project gets it with no backfill
migration: the row is created the first time the project is listed. It cannot be deleted
(the delete endpoint guards `kind='default'`), and it lands Active.

FOUR defaults ship, ALL ungated: "Review PR", "Fix PR comments", the Pointer graph, and
"Debug a report". The two PR graphs are the SAME node shapes the canvas templates produce,
fully configured so they run as shipped (manual.pr trigger + a PR number).

Materialization is get-or-create only: it never overwrites a row that already exists, so a
user's edits to their copy are preserved. The ONE exception is per-node and
provenance-checked: an agent step whose cfg is byte-equal to something a seed SHIPPED (the
current seed minus the sources switch, or any variant pinned in `seed_legacy.py`) is
upgraded to the current seed on the next materialize (`_upgrade_seeded_agent_steps`).

The graphs themselves are module-level data in LEAF siblings (`default_workflows_pr_review`,
`default_workflows_fix`, `default_workflows_pointer`, `debug_seed`) and every one of their
names is re-exported here, so `default_workflows.<name>` keeps resolving for
`seed_fix_demo` and `test_seed_lockstep`. This module is the registry and the
materialization; the siblings are the graphs.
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


# The registry of predefined defaults, every one ungated. Add future system workflows here.
DEFAULT_WORKFLOWS = [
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

    WHY a skill is only filled where the template asked: a model is a sensible default for
    every agent step; a rubric is not, and a step with no `skills` key must not be handed
    one. `seed_key` is no longer consulted and is kept only so callers' signatures match.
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


def ensure_default_workflows(project, *, resync=False):
    """Materialize every predefined default workflow for `project` (idempotent).

    Get-or-create only: an existing row is left untouched so user edits survive —
    unless `resync=True` (the explicit "roll the improved template out" path), which
    overwrites nodes/edges/name but never flips the user's is_active. EVERY default
    materializes in EVERY project, ungated. Returns the list of default
    WorkflowDefinitions materialized for the project.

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
            nodes, upgraded = _upgrade_seeded_agent_steps(
                d.nodes or [],
                tpl['nodes'],
                LEGACY_AGENT_CFGS.get(tpl['seed_key'], {}),
                lambda ns: _nodes_for_seed(ns, project),
            )
            if upgraded:
                now = timezone.now()
                won = WorkflowDefinition.objects.filter(pk=d.pk, version=d.version).update(
                    nodes=nodes, updated_at=now
                )
                if won:
                    d.nodes, d.updated_at = nodes, now
                    _log.info(
                        'seeded default brought up to the current template: '
                        'project=%s seed=%s nodes=%s',
                        project.id,
                        tpl['seed_key'],
                        upgraded,
                    )
        out.append(d)
    return out
