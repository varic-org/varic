"""The graph the workflow-canvas gates open: a pull request review with a three-way
fan-out, a fan-in, two steps that call no model, and a gate.

Plain data plus `graph(skill_ids)`, which fills each agent step's skill from the project's
own skill ids and names a model, as a person saving the graph in the builder would.
"""

import json

NAME = 'Review PR'
MODEL = 'tier:best'

_TOOLS = '["read_file","list_files"]'


def _agent(nid, label, skill, sub, cfg):
    return {
        'id': nid,
        'type': 'agent',
        'config': {
            'label': label,
            'sub': sub,
            'ic': '🧠',
            'cfg': {'use_project_sources': 'true', **cfg},
        },
        'skill': skill,
    }


_LENSES = [
    ('correctness', 'Correctness & tests', 'PR Review'),
    ('security', 'Security', 'Security Review'),
    ('structure', 'Structure & duplication', 'Code Structure Review'),
]

_NODES = [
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
    _agent(
        'group',
        'Group related files',
        'Group related files',
        'skill · by subsystem, not by count',
        {'tools': _TOOLS, 'input': '{{ read }}', 'hydrate_from': 'files.path'},
    ),
    *[
        _agent(nid, label, skill, f'skill · {skill} · per group', {'input': '{{ group.groups }}'})
        for nid, label, skill in _LENSES
    ],
    _agent(
        'agree',
        'Mark agreements',
        'Mark agreements',
        'skill · all lenses together',
        {'tools': _TOOLS, 'run_mode': 'all'},
    ),
    _agent(
        'refute',
        'Refute each finding',
        'Refute the finding',
        'skill · once per finding',
        {'tools': _TOOLS, 'input': '{{ agree.findings }}', 'merge_into_item': 'true'},
    ),
    _agent(
        'summary',
        'Write the summary',
        'Write the review summary',
        'skill · themes, not a list',
        {'tools': _TOOLS, 'input': '{{ keep.items }}', 'run_mode': 'all'},
    ),
    {
        'id': 'keep',
        'type': 'transform',
        'config': {
            'label': 'Drop refuted findings',
            'sub': 'filter · verdict is not REFUTED',
            'ic': '⚙',
            'cfg': {
                'input': '{{ refute }}',
                'op': 'filter',
                'where_field': 'verdict',
                'where_is': 'not_equals',
                'where_value': 'REFUTED',
            },
        },
    },
    {
        'id': 'anyleft',
        'type': 'condition',
        'config': {
            'label': 'Only if anything survived',
            'sub': 'no model — just a check',
            'ic': '◆',
            'cfg': {'input': '{{ keep }}', 'field': '{{ keep.items }}', 'is': 'not_empty'},
        },
    },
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

EDGES = [
    {'source': 'start', 'target': 'read'},
    {'source': 'read', 'target': 'group'},
    *[{'source': 'group', 'target': nid} for nid, _l, _s in _LENSES],
    *[{'source': nid, 'target': 'agree'} for nid, _l, _s in _LENSES],
    {'source': 'agree', 'target': 'refute'},
    {'source': 'refute', 'target': 'keep'},
    {'source': 'keep', 'target': 'anyleft'},
    {'source': 'anyleft', 'target': 'summary', 'branch': 'yes'},
    {'source': 'summary', 'target': 'gate'},
]


def graph(skill_ids: dict) -> list:
    """The nodes, each agent step naming `MODEL` and its skill's id from `skill_ids`
    ({skill name: id})."""
    nodes = []
    for node in _NODES:
        node = dict(node)
        skill = node.pop('skill', None)
        if skill is not None:
            cfg = {
                **node['config']['cfg'],
                'model': MODEL,
                'skills': json.dumps([skill_ids[skill]]),
            }
            node['config'] = {**node['config'], 'cfg': cfg}
        nodes.append(node)
    return nodes
