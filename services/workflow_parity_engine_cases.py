"""Parity cases for the ENGINE ITSELF: wiring, iteration, and the agent step.

Split out of workflow_parity_cases.py (file-size ratchet); assembled back into
`CASES` there, which is the only name either runner imports. These are the cases
about how the graph RUNS — what reaches a node, how many times it runs, and what
happens when the model does not honour a declared shape.
"""

from workflow_parity_kit import (
    SKILL,
    Case,
    _want,
    _want_status,
    edge,
    node,
)


def _check_sources_are_offered(outputs, status):
    """`sources_are_offered_on_both_planes` (OWNED_MCP_CLIENT §7, R326 v1).

    A step asking for the project's sources RUNS on every plane, through the one owned
    MCP client, and the run SAYS which sources it was offered — even when the answer is
    none. This used to be "runs, or refuses by name" while the desktop plane had no
    client; the refusal is gone, and the claim is now symmetric in substance rather than
    only in wording. The one runtime that may still refuse is a CLI harness that cannot
    host the client (Codex), and that refusal is pinned by name in each plane's
    own suite (`orchestrator/tests/test_workflow_sources.py`), not here: this case runs
    the scripted model on the plane's default path, where a refusal would be a drift.
    """
    _want_status(status, 'done', "a step set to use the project's sources must RUN")
    _want(
        (outputs.get('step') or {}).get('output'),
        'cart.py:88 raises on an empty basket',
        "the sourced step's answer must reach its outputs like any other agent step's",
    )


def _nodes_sources_are_offered(nodes):
    step = nodes.get('step') or {}
    if step.get('status') != 'done':
        raise AssertionError(
            "a step set to use the project's sources was not run — it was "
            f'{step.get("status")!r} ({step.get("error")!r}). Silently skipping the switch '
            'is the one unacceptable answer, because the run then looks like one that '
            'used them; refusing is no longer one either, because every plane has the '
            'client.'
        )
    offered = [e for e in step.get('trace') or [] if e.get('kind') == 'sources']
    if len(offered) != 1:
        raise AssertionError(
            'a sourced step must report its sources EXACTLY ONCE on the run (`sources` '
            f'with `used` and `not_reached`) — found {len(offered)} such event(s). A step '
            'that used none must still say so, or a reader cannot tell "none attached" '
            'from "never looked".'
        )
    for key in ('used', 'not_reached'):
        if not isinstance(offered[0].get(key), list):
            raise AssertionError(f'the `sources` event must carry `{key}` as a list')


_REMOVED = {'name': 'source #999', 'reason': 'not a connection of this project'}


def _check_selected_source_missing(outputs, status):
    """`a_selected_source_that_no_longer_exists_is_named_on_both_planes` (R325/R330).
    A node may restrict a step to connection ids; an id with no row
    behind it — deleted in Integrations, or a definition copied from another project —
    is a source that could not be asked, and it reaches the OUTPUT by name on every
    plane. A plane that ignored the key would report nothing missing, and a diagnosis
    would read complete."""
    _check_sources_are_offered(outputs, status)
    _want(
        (outputs.get('step') or {}).get('not_reached'),
        [f'{_REMOVED["name"]} — {_REMOVED["reason"]}'],
        'a selected source with no row must be named on the output as removed',
    )


def _nodes_selected_source_missing(nodes):
    _nodes_sources_are_offered(nodes)
    offered = [e for e in nodes['step'].get('trace') or [] if e.get('kind') == 'sources']
    _want(offered[0]['used'], [], 'nothing was offered — the only named id has no row')
    _want(
        offered[0]['not_reached'],
        [_REMOVED],
        'the `sources` event must name the missing id with the removed reason',
    )


def _check_linear(outputs, status):
    _want_status(status, 'done', 'a linear graph must run to completion')
    _want(
        outputs.get('a'),
        {'value': 'A'},
        'each node must publish its own outputs into the run context',
    )
    _want(
        outputs.get('b'),
        {'got': 'A'},
        'a node must be able to bind ONE FIELD of an upstream node via '
        '{{ nodeid.field }}, resolved before it runs',
    )


def _check_fan_in(outputs, status):
    _want_status(status, 'done', 'a converging graph must run to completion')
    _want(
        outputs.get('sink', {}).get('got'),
        {'a': {'value': 'A'}, 'b': {'value': 'B'}, 'c': {'value': 'C'}},
        'a node with TWO OR MORE predecessors must receive EVERY predecessor, as a '
        'dict keyed by node id — binding only the first silently drops the rest and '
        'still reports a successful run',
    )


def _check_labelled_fan_out_into_one_step(outputs, status):
    _want_status(status, 'done', 'a labelled fan-out into one step must run to completion')
    _want(
        outputs.get('fix', {}).get('got'),
        {'branches': ['critical', 'major'], 'value': 'the comments'},
        'a step fed by SEVERAL LABELLED EDGES FROM ONE SOURCE has ONE predecessor and must '
        "receive that source's whole output. Count edges instead of distinct sources and it "
        'falls between the two rules: the single-predecessor bind declines at 3 and the '
        'fan-in, which does count distinct sources, declines at 1 — so the step runs on '
        'NOTHING and the run still reports done. This is the shipped "Fix PR comments" '
        'graph: classify -[critical|major|minor]-> the coding run',
    )


def _check_unknown_field(outputs, status):
    _want_status(
        status,
        'failed',
        'a binding to a field the upstream node never produced must FAIL the '
        'node — binding None would hand a step data it cannot tell apart from '
        'a real empty answer',
    )
    if outputs.get('b'):
        raise AssertionError(
            'the node ran and published outputs instead of failing on a '
            f'binding it could not resolve: {outputs["b"]!r}'
        )


def _check_repeat(outputs, status):
    _want_status(status, 'done', 'a repeated step must run to completion')
    _want(
        outputs.get('each'),
        [{'got': 'x'}, {'got': 'y'}, {'got': 'z'}],
        'a step whose resolved `input` is a LIST must run ONCE PER ITEM and return one '
        'result per item, in order — iteration is a property of the data, so whichever '
        'step last handed on a list makes the next one repeat',
    )


def _check_run_mode_all(outputs, status):
    _want_status(status, 'done', 'a collapsed step must run to completion')
    _want(
        outputs.get('together'),
        {'got': [1, 2, 3]},
        "`run_mode: 'all'` must collapse the fan back to ONE run over the whole list — "
        'it is how a gate, a summary or a de-duplication pass sees everything at once',
    )


def _check_merge_into_item(outputs, status):
    _want_status(status, 'done', 'a merging step must run to completion')
    _want(
        outputs.get('judged'),
        [
            {'file': 'a.py', 'line': 10, 'severity': 'low', 'verdict': 'refuted'},
            {'file': 'b.py', 'line': 3, 'severity': 'low', 'verdict': 'refuted'},
        ],
        "`merge_into_item: true` must lay the step's result OVER the item it ran on: "
        "the item's own fields (file, line — where a review comment lands) survive, "
        'and a field the step corrected (severity) wins',
    )


def _check_failing_item(outputs, status):
    _want_status(
        status,
        'handled',
        'a repeated step with a failed item must settle the run as `handled`, '
        'never as a clean `done`',
    )
    got = outputs.get('work')
    if not isinstance(got, list):
        raise AssertionError(f'a repeated step must return a list of results, got {got!r}')
    _want(
        len(got),
        3,
        'CARDINALITY IS PRESERVED: a failing item carries its error IN PLACE — failing '
        'the node would discard the good results and dropping the item would be a '
        'silent truncation',
    )
    _want(got[0], {'doubled': 2}, 'items before the failure keep their result')
    _want(got[2], {'doubled': 6}, 'items after the failure still run')
    if 'error' not in (got[1] or {}):
        raise AssertionError(f'the failed item must carry its error, got {got[1]!r}')
    _want(got[1].get('item_index'), 1, 'a failed item says WHICH item it was')


def _check_shape_enforced(outputs, status):
    _want_status(status, 'done', 'a shaped step whose second reply matches must succeed')
    got = outputs.get('step') or {}
    groups = got.get('groups')
    if not isinstance(groups, list):
        raise AssertionError(
            'a skill that DECLARES an output shape must have it ENFORCED: the declared '
            "keys land at the top level of the step's outputs so the next step can bind "
            "them by name. A shape miss is retried ONCE (this case's first reply is "
            f'prose, its second is valid). Got: {got!r}'
        )
    _want(
        [g.get('name') for g in groups],
        ['auth', 'ui'],
        "the parsed shape carries the model's actual answer",
    )


def _check_second_shape_miss_fails(outputs, status):
    _want_status(
        status,
        'failed',
        'a step that declares an output shape and misses it TWICE must FAIL. '
        'Passing prose downstream dressed as data is the failure this exists to '
        'refuse: the next step would have nothing to repeat over and would '
        'report green',
    )


def _check_mode_from_shape(outputs, status):
    _want_status(status, 'done', 'a free-form step over a diff must run to completion')
    got = outputs.get('step') or {}
    if got.get('review') or 'findings' in got:
        raise AssertionError(
            'A STEP REVIEWS BECAUSE ITS SKILL SAYS SO, NOT BECAUSE ITS INPUT HAS A `diff` '
            "KEY. This step's skill declares `body`, not `findings[]`, so it must run as "
            'a free-form step over the diff. Sniffing the input cannot tell two reviewers '
            'apart by their skill, and already needed a carve-out to stop the comment-fix '
            f'flow being read as a review. Got: {got!r}'
        )
    if not got.get('body'):
        raise AssertionError(f'the step must return its declared `body`, got {got!r}')


ENGINE_CASES = [
    # ── the spine: ordering, bindings, convergence ────────────────────────────
    Case(
        name='a linear graph runs in order and each output is bindable by the next',
        nodes=[node('a', 'emit', value='A'), node('b', 'echo', input='{{ a.value }}')],
        edges=[edge('a', 'b')],
        check=_check_linear,
    ),
    Case(
        name='a converging node receives every predecessor, keyed by node id',
        nodes=[
            node('a', 'emit', value='A'),
            node('b', 'emit', value='B'),
            node('c', 'emit', value='C'),
            node('sink', 'echo'),
        ],
        edges=[edge('a', 'sink'), edge('b', 'sink'), edge('c', 'sink')],
        check=_check_fan_in,
    ),
    Case(
        name='several labelled edges from one source still bind that source',
        nodes=[
            node('classify', 'route', branches=['critical', 'major'], value='the comments'),
            node('fix', 'echo'),
        ],
        edges=[
            edge('classify', 'fix', 'critical'),
            edge('classify', 'fix', 'major'),
            edge('classify', 'fix', 'minor'),
        ],
        check=_check_labelled_fan_out_into_one_step,
    ),
    Case(
        name='a binding to an unknown upstream field fails the node, never binds None',
        nodes=[node('a', 'emit', value='A'), node('b', 'echo', input='{{ a.nope }}')],
        edges=[edge('a', 'b')],
        check=_check_unknown_field,
    ),
    # ── iteration: a property of the DATA, not of a drawn construct ───────────
    Case(
        name='a list input runs the step once per item, cardinality preserved',
        nodes=[
            node('src', 'emit', value=['x', 'y', 'z']),
            node('each', 'echo', input='{{ src.value }}'),
        ],
        edges=[edge('src', 'each')],
        check=_check_repeat,
    ),
    Case(
        name="run_mode 'all' collapses the fan back to one run over the whole list",
        nodes=[
            node('src', 'emit', value=[1, 2, 3]),
            node('together', 'echo', input='{{ src.value }}', run_mode='all'),
        ],
        edges=[edge('src', 'together')],
        check=_check_run_mode_all,
    ),
    Case(
        name="merge_into_item lays the result over the item, keeping the item's fields",
        nodes=[
            node(
                'src',
                'emit',
                value=[
                    {'file': 'a.py', 'line': 10, 'severity': 'critical'},
                    {'file': 'b.py', 'line': 3, 'severity': 'major'},
                ],
            ),
            node(
                'judged',
                'judge',
                input='{{ src.value }}',
                merge_into_item=True,
                verdict={'verdict': 'refuted', 'severity': 'low'},
            ),
        ],
        edges=[edge('src', 'judged')],
        check=_check_merge_into_item,
    ),
    Case(
        name='a failing item is carried in place and the run settles as handled',
        nodes=[
            node('src', 'emit', value=[1, 2, 3]),
            node('work', 'boom', input='{{ src.value }}', boom_on=2),
        ],
        edges=[edge('src', 'work')],
        check=_check_failing_item,
    ),
    # ── one switch, and every plane honours it ────────────────────────────────
    Case(
        name='sources_are_offered_on_both_planes',
        nodes=[
            node('src', 'emit', value={'text': 'checkout is 500ing'}),
            node(
                'step',
                'agent',
                input='{{ src.value }}',
                instructions='find the root cause',
                model='claude-haiku-4-5-20251001',
                use_project_sources=True,
            ),
        ],
        edges=[edge('src', 'step')],
        replies=('cart.py:88 raises on an empty basket',),
        check=_check_sources_are_offered,
        check_nodes=_nodes_sources_are_offered,
    ),
    Case(
        name='a_selected_source_that_no_longer_exists_is_named_on_both_planes',
        nodes=[
            node('src', 'emit', value={'text': 'checkout is 500ing'}),
            node(
                'step',
                'agent',
                input='{{ src.value }}',
                instructions='find the root cause',
                model='claude-haiku-4-5-20251001',
                use_project_sources='true',
                sources_selected='[999]',
            ),
        ],
        edges=[edge('src', 'step')],
        replies=('cart.py:88 raises on an empty basket',),
        check=_check_selected_source_missing,
        check_nodes=_nodes_selected_source_missing,
    ),
    # ── the agent step: a declared shape is a contract, not a hope ────────────
    Case(
        name='a declared output shape is enforced, with one retry',
        nodes=[
            node('src', 'emit', value={'text': 'two files changed'}),
            node(
                'step',
                'agent',
                input='{{ src.value }}',
                instructions='group the changes',
                skills=SKILL,
                model='claude-haiku-4-5-20251001',
            ),
        ],
        edges=[edge('src', 'step')],
        skill_returns=('groups[]', 'name', 'rationale'),
        replies=(
            'Sure! Here are the groups I would suggest, broadly speaking.',
            '{"groups": [{"name": "auth", "rationale": "login"},'
            ' {"name": "ui", "rationale": "buttons"}]}',
        ),
        check=_check_shape_enforced,
    ),
    Case(
        name='a second shape miss fails the node instead of passing prose downstream',
        nodes=[
            node('src', 'emit', value={'text': 'two files changed'}),
            node(
                'step',
                'agent',
                input='{{ src.value }}',
                instructions='group the changes',
                skills=SKILL,
                model='claude-haiku-4-5-20251001',
            ),
        ],
        edges=[edge('src', 'step')],
        skill_returns=('groups[]', 'name', 'rationale'),
        replies=(
            'Sure! Here are the groups, broadly speaking.',
            'Apologies — as I said, the changes group into auth and ui.',
        ),
        check=_check_second_shape_miss_fails,
    ),
    Case(
        name='a step reviews because its skill declares findings, not because it saw a diff',
        nodes=[
            node(
                'src',
                'emit',
                value={'diff': '--- a/x.py\n+++ b/x.py\n+print(1)\n', 'repo': 'o/r', 'number': 7},
            ),
            node(
                'step',
                'agent',
                input='{{ src.value }}',
                instructions='summarise this change',
                skills=SKILL,
                model='claude-haiku-4-5-20251001',
            ),
        ],
        edges=[edge('src', 'step')],
        skill_returns=('body:markdown',),
        replies=('{"body": "one line was added to x.py"}',),
        check=_check_mode_from_shape,
    ),
]
