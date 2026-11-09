"""The "Review PR" default graph — the lens panel, its pipeline, and the two cheap steps.

Pure module-level data, lifted out of `default_workflows.py` unchanged. A LEAF: it
imports nothing, from a sibling or from anywhere else, so the parent and the fix graph
can both read it without any chance of a cycle.

`_GROUPING`, `_LENSES` and `_PIPELINE` stay plain module-level literals because
`test_seed_lockstep` compares them literal-for-literal against the local plane's copies.
It reaches them by importing `default_workflows` (which re-exports every one of them),
never by opening this file — the `ast` reading in that suite is aimed at
`orchestrator/workflow_store.py`, on the other plane.
"""

# ── "Review PR": trigger(manual.pr) → read(pr.diff) → agent(review) → gate ────
# The agent node fed a PR diff runs in review mode (structured findings + the
# review target carried forward); the gate parks one proposal per finding and
# approval aggregates them into ONE GitHub review (create_review, inline
# comments + verdict) — the run_builder/#257 path proven on uat.
_GROUPING = (
    'group',
    'Group related files',
    'Group related files',
    'skill · by subsystem, not by count',
    {'input': '{{ read }}', 'hydrate_from': 'files.path'},
)

_LENSES = [
    ('correctness', 'Correctness & tests', 'PR Review'),
    ('security', 'Security', 'Security Review'),
    ('structure', 'Structure & duplication', 'Code Structure Review'),
]

# The pipeline after the lenses, in the order `.claude/workflows/pr-review.js` runs it:
# collect what every lens found, try to DISPROVE each one, then write the prose a human
# reads first. Each is an ordinary agent step — the skill is the only difference.
_PIPELINE = [
    # (node id, label, skill, sub, extra cfg)
    (
        'agree',
        'Mark agreements',
        'Mark agreements',
        'skill · all lenses together',
        {'run_mode': 'all'},
    ),
    (
        'refute',
        'Refute each finding',
        'Refute the finding',
        'skill · once per finding',
        {'input': '{{ agree.findings }}', 'merge_into_item': 'true'},
    ),
    (
        'summary',
        'Write the summary',
        'Write the review summary',
        'skill · themes, not a list',
        {'input': '{{ keep.items }}', 'run_mode': 'all'},
    ),
]

# Two steps that call NO model. Dropping a refuted finding is a filter and asking whether
# anything survived is a comparison — neither is a judgement, and both used to be buried
# inside the gate's `collect_findings` where no user could see or change them.
#
# The condition is what makes a clean PR honest: it used to reach the gate and park a
# checkpoint that said "nothing to approve", which reads like a step that quietly did
# nothing. Now the graph ENDS, and the skipped steps carry the reason that ended them.
_CHEAP = [
    (
        'keep',
        'transform',
        'Drop refuted findings',
        'filter · verdict is not REFUTED',
        {
            'input': '{{ refute }}',
            'op': 'filter',
            'where_field': 'verdict',
            'where_is': 'not_equals',
            'where_value': 'REFUTED',
        },
    ),
    (
        'anyleft',
        'condition',
        'Only if anything survived',
        'no model — just a check',
        {'input': '{{ keep }}', 'field': '{{ keep.items }}', 'is': 'not_empty'},
    ),
]

# (KEEP IN LOCKSTEP with orchestrator/workflow_store.DEFAULT_WORKFLOWS.) This plane used
# to seed ONE agent with every rubric concatenated — the two things that make the method
# trustworthy, independent lenses agreeing and a verifier that can downgrade its own
# side's findings, were both structurally impossible in a single call.
_PR_REVIEW_NODES = (
    [
        {
            'id': 'start',
            'type': 'trigger',
            'config': {
                'label': 'Run manually · PR #',
                'sub': 'Manual · pr_number',
                'ic': '▶',
                'cfg': {'trigger': 'manual.pr'},
            },
        },
        {
            'id': 'read',
            'type': 'read',
            'config': {
                'label': 'Fetch PR diff',
                'sub': 'GitHub · whole diff + per-file',
                'ic': '👁',
                'cfg': {'integration': 'github', 'capability': 'pr.diff'},
            },
        },
    ]
    + [
        # cfg.model and cfg.skills are filled at MATERIALIZE time by _nodes_for_seed — this
        # project's flagship, and the id of the NAMED skill in this project. A lens is a
        # reviewer because its skill declares findings[], so the name matters.
        {
            'id': _GROUPING[0],
            'type': 'agent',
            'config': {
                'label': _GROUPING[1],
                'sub': _GROUPING[3],
                'ic': '🧠',
                'cfg': {
                    'skills': '[]',
                    '_seed_skill': _GROUPING[2],
                    'tools': '["read_file","list_files"]',
                    'use_project_sources': 'true',
                    **_GROUPING[4],
                },
            },
        },
    ]
    + [
        # Each lens repeats ONCE PER GROUP: `{{ group.groups }}` is a list, and a step handed
        # a list runs once per item. Every group carries its own slice of the diff.
        #
        # NO `tools` HERE, and the omission is the honest half of R339. A lens declares
        # `findings[]` and is handed a diff, so it runs through the REVIEW layer — which has
        # its own prompt contract and no tool loop. `read_file` on these three would render
        # as a capability on the canvas, emit `tools_unavailable` on every run, and do
        # nothing: a control that looks like it does something and does nothing, which is
        # the exact anti-pattern the sources decision rejected. The other four panel steps
        # do not review, so they carry it. When the review layer can offer tools, this is
        # one line and these three join them.
        {
            'id': nid,
            'type': 'agent',
            'config': {
                'label': label,
                'sub': f'skill · {skill} · per group',
                'ic': '🧠',
                'cfg': {
                    'skills': '[]',
                    '_seed_skill': skill,
                    'use_project_sources': 'true',
                    'input': '{{ group.groups }}',
                },
            },
        }
        for nid, label, skill in _LENSES
    ]
    + [
        {
            'id': nid,
            'type': 'agent',
            'config': {
                'label': label,
                'sub': sub,
                'ic': '🧠',
                'cfg': {
                    'skills': '[]',
                    '_seed_skill': skill,
                    'tools': '["read_file","list_files"]',
                    'use_project_sources': 'true',
                    **extra,
                },
            },
        }
        for nid, label, skill, sub, extra in _PIPELINE
    ]
    + [
        {
            'id': nid,
            'type': ntype,
            'config': {
                'label': label,
                'sub': sub,
                'ic': '⚙' if ntype == 'transform' else '◆',
                'cfg': dict(extra),
            },
        }
        for nid, ntype, label, sub, extra in _CHEAP
    ]
    + [
        {
            'id': 'gate',
            'type': 'gate',
            'config': {
                'label': 'Approve the review',
                'sub': 'verified findings → one GitHub review',
                'ic': '🧑‍⚖️',
                'cfg': {},
            },
        },
    ]
)
_PR_REVIEW_EDGES = (
    [
        {'source': 'start', 'target': 'read'},
        {'source': 'read', 'target': _GROUPING[0]},
    ]
    + [{'source': _GROUPING[0], 'target': nid} for nid, _l, _s in _LENSES]
    + [{'source': nid, 'target': 'agree'} for nid, _l, _s in _LENSES]
    + [
        {'source': 'agree', 'target': 'refute'},
        {'source': 'refute', 'target': 'keep'},
        {'source': 'keep', 'target': 'anyleft'},
        # ONLY the `yes` path continues. A clean PR ends HERE, and the steps it never reached
        # carry the reason that ended them — instead of parking a human at a checkpoint with
        # nothing to approve, which reads like a step that did nothing.
        {'source': 'anyleft', 'target': 'summary', 'branch': 'yes'},
        # ONE edge into the gate. It reads the findings and the PR target from the RUN, not
        # from the wire — wiring every producer in gave it four edges spanning the whole
        # canvas and a graph nobody could follow.
        {'source': 'summary', 'target': 'gate'},
    ]
)
