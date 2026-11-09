"""Parity cases for the steps that call NO model: transforms and conditions.

Split out of workflow_parity_cases.py (file-size ratchet); assembled back into
`CASES` there, which is the only name either runner imports. These are the cases
about deterministic shaping (dedupe/filter/sort) and deciding (condition routing),
plus the one case that composes both with a reasoning step in the middle.
"""

from workflow_parity_kit import (
    SKILL,
    Case,
    _want,
    _want_status,
    edge,
    node,
)

# ── deterministic shaping and deciding (no model call) ────────────────────────


def _check_transform_dedupe(outputs, status):
    _want_status(status, 'done', 'a transform must run to completion')
    got = outputs.get('cut') or {}
    _want(
        got.get('items'),
        [{'id': 'a', 'n': 1}, {'id': 'b', 'n': 2}, {'n': 4}],
        'a `dedupe` transform keeps the FIRST occurrence of each key, and an item that '
        'lacks the key is one bucket rather than a dropped row',
    )
    _want(
        got.get('count'), 3, '`count` is published alongside `items` so it is bindable on its own'
    )
    _want(
        got.get('output'),
        'dedupe by `id`: 4 → 3 (1 removed; 1 item without `id`)',
        'a transform SAYS what it did — how many rows it removed and how many lacked '
        'the field. A shaping step whose result nobody can explain is the silent '
        'truncation this engine refuses everywhere else',
    )


def _check_transform_filter(outputs, status):
    _want_status(status, 'done', 'a transform must run to completion')
    got = outputs.get('cut') or {}
    _want(
        got.get('items'),
        [{'sev': 'high', 'f': 'a'}, {'sev': 'high', 'f': 'c'}],
        'a `filter` transform keeps exactly the items its comparison matches',
    )
    _want(
        got.get('output'),
        "filter where `sev` equals 'high': 4 → 2 (2 dropped; 1 item without `sev`)",
        'a filter reports what it dropped AND how many items never had the field — an '
        'item silently failing a comparison it could not make is how a filter lies',
    )


def _check_transform_sort(outputs, status):
    _want_status(status, 'done', 'a transform must run to completion')
    got = outputs.get('cut') or {}
    _want(
        got.get('items'),
        [{'n': 1}, {'n': 2}, {'n': 3}, {'x': 0}],
        'a `sort` transform orders by the field and puts items WITHOUT it LAST — '
        'never crashing on the comparison and never dropping them',
    )
    _want(
        got.get('output'),
        'sort by `n` ascending: 4 items (1 without `n`, last)',
        'a sort says how many items had no value to sort on',
    )


def _check_transform_needs_a_list(outputs, status):
    _want_status(
        status,
        'failed',
        'a transform handed something that is not a list, and not an object '
        'holding exactly one, must FAIL. Returning [] would read downstream as '
        '"there was nothing to do" — the silent truncation this engine refuses',
    )
    got = outputs.get('cut') or {}
    # A failed node still publishes `{'error': {...}}` so the run panel can badge it —
    # what must never appear is a RESULT, which downstream would read as a real answer.
    if 'items' in got or 'count' in got:
        raise AssertionError(
            'the transform published a result instead of failing on an '
            f'input it could not shape: {got!r}'
        )


def _nodes_transform_needs_a_list(nodes):
    err = (nodes.get('cut') or {}).get('error') or ''
    if 'str' not in err:
        raise AssertionError(
            'the failure must NAME WHAT IT GOT, so the fix is the binding rather than a '
            f'guess. Got: {err!r}'
        )


def _check_findings_only_is_enforced(outputs, status):
    """`findings[]` used to be filtered OUT of the shape check, on the grounds that the
    review path owns it. But the review path returns earlier, so the filter could only fire
    where nothing else would honour the declaration — a skill declaring only `findings[]`
    on a step with no diff fell through to free text. Declared, and silently inert.

    A shape that does nothing is worse than no shape: the canvas offers `{{ step.findings }}`
    downstream and the binding resolves to nothing at run time."""
    _want_status(status, 'done', 'a shaped step whose reply matches must complete')
    got = outputs.get('step') or {}
    _want(
        got.get('shaped'),
        True,
        'the declaration was ignored — the step ran free-form and the shape was inert',
    )
    _want(
        isinstance(got.get('findings'), list),
        True,
        'the declared container must land at the top level so a later step can bind it',
    )


def _check_condition_routes(outputs, status):
    _want_status(
        status,
        'done',
        'a run that legitimately took one branch is still `done` — a condition '
        'is not a failure and must not invent a new run status',
    )
    got = outputs.get('cond') or {}
    _want(
        got.get('branch'),
        'yes',
        'a `condition` routes on `branch` (`yes` / `no`), which the engine already '
        'follows — deciding needs no new routing and no model call',
    )
    _want(got.get('checked'), 0, '`checked` publishes the value the condition actually compared')
    _want(
        got.get('output'),
        "condition: `count` = 0 · equals '0' → yes",
        'the condition names the comparison and the result in one line, because that '
        'line is what explains every node downstream of the branch it did not take',
    )
    _want(outputs.get('taken'), {'got': 'hit-yes'}, 'the node on the taken branch runs')
    missed = outputs.get('missed') or {}
    if set(missed) - {'not_reached'}:
        raise AssertionError(f'the node on the NOT-taken branch must not run, got {missed!r}')
    # The reason lives in OUTPUTS, not only the trace: a run-detail row does not carry a
    # trace, so a reason written only there is invisible to the panel that needs it — and
    # a column of grey skipped steps with no reason is indistinguishable from a broken run.
    _want(
        'cond' in str(missed.get('not_reached') or ''),
        True,
        'a skipped node must name the check that skipped it, where the API can see it: '
        f'got {missed!r}',
    )


def _nodes_condition_routes(nodes):
    missed = nodes.get('missed') or {}
    _want(missed.get('status'), 'skipped', "the not-taken branch's node is SKIPPED")
    trace = missed.get('trace') or []
    reason = ' '.join(str(e.get('reason') or '') for e in trace)
    if 'cond' not in reason:
        raise AssertionError(
            'A SKIPPED NODE MUST BE ATTRIBUTABLE TO THE DECISION THAT SKIPPED IT. Today '
            'unreached nodes are marked SKIPPED with no reason, so a run that took the '
            '`no` branch reads as "it all ran" when half of it did not. The reason must '
            f'name the condition. Trace was: {trace!r}'
        )
    if 'equals' not in reason:
        raise AssertionError(
            "the reason must carry the condition's own line, so the skip is readable "
            f'without opening another node. Trace was: {trace!r}'
        )


def _check_transform_feeds_a_repeat(outputs, status):
    _want_status(status, 'done', 'a transform feeding a repeated step must complete')
    got = outputs.get('each')
    if not isinstance(got, list):
        raise AssertionError(
            'THIS IS THE COMPOSITION THE PRIMITIVES EXIST FOR: a transform emits a list '
            'under `items`, and a step bound to that list runs ONCE PER ITEM. If shaping '
            'data cannot drive iteration, the transform is a dead end and the only way to '
            f'reshape a list on the canvas is still to pay a model to do it. Got: {got!r}'
        )
    _want(
        [r.get('body') for r in got],
        ['first', 'second'],
        'the repeated step ran once per DEDUPED item, in order — two items, not the '
        'three the source emitted',
    )


DATA_CASES = [
    # ── shaping data with no model call (P2) ──────────────────────────────────
    Case(
        name='a transform dedupes by a key and reports what it removed',
        nodes=[
            node(
                'src',
                'emit',
                value=[{'id': 'a', 'n': 1}, {'id': 'b', 'n': 2}, {'id': 'a', 'n': 3}, {'n': 4}],
            ),
            node('cut', 'transform', input='{{ src.value }}', op='dedupe', by='id'),
        ],
        edges=[edge('src', 'cut')],
        check=_check_transform_dedupe,
    ),
    Case(
        name='a transform filters a list by a comparison',
        nodes=[
            node(
                'src',
                'emit',
                value=[
                    {'sev': 'high', 'f': 'a'},
                    {'sev': 'low', 'f': 'b'},
                    {'sev': 'high', 'f': 'c'},
                    {'f': 'd'},
                ],
            ),
            node(
                'cut',
                'transform',
                input='{{ src.value }}',
                op='filter',
                where_field='sev',
                where_is='equals',
                where_value='high',
            ),
        ],
        edges=[edge('src', 'cut')],
        check=_check_transform_filter,
    ),
    Case(
        name='a transform sorts by a field, with missing values last',
        nodes=[
            node('src', 'emit', value=[{'n': 3}, {'n': 1}, {'x': 0}, {'n': 2}]),
            node('cut', 'transform', input='{{ src.value }}', op='sort', by='n'),
        ],
        edges=[edge('src', 'cut')],
        check=_check_transform_sort,
    ),
    Case(
        name='a transform handed a non-list fails the node instead of returning empty',
        nodes=[
            node('src', 'emit', value='not a list'),
            node('cut', 'transform', input='{{ src.value }}', op='count'),
        ],
        edges=[edge('src', 'cut')],
        check=_check_transform_needs_a_list,
        check_nodes=_nodes_transform_needs_a_list,
    ),
    Case(
        name='a skill declaring ONLY findings[] is enforced when nothing else will be',
        nodes=[
            node('src', 'emit', value={'text': 'two problems here'}),
            node(
                'step',
                'agent',
                input='{{ src.value }}',
                instructions='list the problems',
                skills=SKILL,
                model='claude-haiku-4-5-20251001',
            ),
        ],
        edges=[edge('src', 'step')],
        # No `diff` on the input, so this is NOT the review path — and there is nothing
        # else to honour the declaration if the shape check skips it.
        # ONLY the container, deliberately. The old filter stripped `findings[]` and kept
        # whatever else was declared — so a skill declaring `findings[] · file · line` was
        # still shaped, and a case written that way passes either way. The hole is a
        # declaration that is NOTHING BUT findings[].
        skill_returns=('findings[]',),
        replies=('{"findings": [{"file": "a.py", "line": 3}]}',),
        check=_check_findings_only_is_enforced,
    ),
    # ── deciding with no model call (P3) ──────────────────────────────────────
    Case(
        name='a condition routes yes/no and the branch it did not take says why',
        nodes=[
            node('src', 'emit', value={'count': 0}),
            node(
                'cond',
                'condition',
                input='{{ src.value }}',
                field='count',
                **{'is': 'equals'},
                value='0',
            ),
            node('taken', 'echo', input='hit-yes'),
            node('missed', 'echo', input='hit-no'),
        ],
        edges=[edge('src', 'cond'), edge('cond', 'taken', 'yes'), edge('cond', 'missed', 'no')],
        check=_check_condition_routes,
        check_nodes=_nodes_condition_routes,
    ),
    # ── the two primitives composed with the reasoning middle ─────────────────
    Case(
        name="a transform's list makes the next agent step repeat, once per item",
        nodes=[
            node('src', 'emit', value=[{'name': 'a'}, {'name': 'a'}, {'name': 'b'}]),
            node('cut', 'transform', input='{{ src.value }}', op='dedupe', by='name'),
            node(
                'each',
                'agent',
                input='{{ cut.items }}',
                instructions='describe it',
                skills=SKILL,
                model='claude-haiku-4-5-20251001',
            ),
        ],
        edges=[edge('src', 'cut'), edge('cut', 'each')],
        skill_returns=('body:markdown',),
        replies=('{"body": "first"}', '{"body": "second"}'),
        check=_check_transform_feeds_a_repeat,
    ),
]
