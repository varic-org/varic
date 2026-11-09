"""Parity cases for what a model pass COSTS: the `{'kind': 'metrics'}` trace event.

Assembled into `CASES` in workflow_parity_cases.py, which is the only name either runner
imports. These are the cases about the numbers a step writes when it calls a model
(docs/private/NODE_OBSERVABILITY_PLAN.md, R334) — one event per pass, on the step that made the
pass and on no other, carrying the counts the scripted reply reported. Without them a
plane that stops metering is invisible: `test_node_metrics` exists on both planes but
each asserts against its own storage, so one going quiet cannot make the other red.

WHAT IS DELIBERATELY NOT COMPARED, and why — so the next reader does not "fix" a case by
comparing them (NODE_OBSERVABILITY_PLAN "What the code said back — PR-2"):

  - `cost_usd`  — real dollars on cloud, NOTIONAL on local (the user's subscription has
                  no marginal price), and the case's fake model id resolves to a priced
                  catalog id on cloud and passes through unpriced on local (§7, and
                  each plane's `_resolve_agent_model`).
  - `notional`  — local writes `True`, cloud writes nothing; the label IS the difference.
  - `cache_write` — only cloud can report one; the local wire folds a write into the
                  input total, so it is always None there and 0 on cloud (§5).
  - `turns`     — only cloud counts API round trips; the CLI's `num_turns` never reaches
                  the local `TurnResult`, so a local pass is always 1 (§6).

The same four are where a future "why don't the planes agree" starts; that is a plan
question, not a case to tighten.
"""

from workflow_parity_kit import (
    SKILL,
    Case,
    Reply,
    Usage,
    _want,
    _want_status,
    edge,
    node,
)

_GROUPS_SHAPE = ('groups[]', 'name', 'rationale')
_GROUPS_JSON = (
    '{"groups": [{"name": "auth", "rationale": "login"}, {"name": "ui", "rationale": "buttons"}]}'
)
_ONE_PASS = Usage(input_tokens=1200, output_tokens=80, cache_read=300)
_MISS, _HIT = Usage(input_tokens=500, output_tokens=40), Usage(input_tokens=700, output_tokens=90)


def _metrics_events(nodes, node_id):
    trace = (nodes.get(node_id) or {}).get('trace') or []
    return [e for e in trace if isinstance(e, dict) and e.get('kind') == 'metrics']


def _want_pass(got, scripted, why):
    """One event against the reply that produced it — the counts a plane cannot get
    wrong without having read the wrong field, or nothing."""
    _want(got.get('passes'), 1, f'{why}: one event is ONE pass, never a merged sum')
    _want(
        got.get('calls'),
        0,
        f'{why}: a pass that called nothing besides the model reports 0 calls — API '
        'round trips are `turns`, not calls, or a bare step reads as having made "1 '
        'call" to nothing (PR-1 §6)',
    )
    _want(
        got.get('output_tokens'),
        scripted.output_tokens,
        f'{why}: `output_tokens` is what the reply reported, on either wire',
    )
    _want(
        got.get('cache_read'),
        scripted.cache_read,
        f'{why}: the portion of the prompt served from cache is NAMED, on either wire — '
        'cloud reads it off `usage`, local off `tokens_cached_input`',
    )
    headline = (
        (got.get('input_tokens') or 0)
        + (got.get('cache_read') or 0)
        + (got.get('cache_write') or 0)
    )
    _want(
        headline,
        scripted.headline,
        f'{why}: input + cache read + cache write must add up to what the vendor bills '
        'as input. The two wires split it differently (Anthropic excludes the cache '
        'counts from `input_tokens`; the local `TurnResult` folds them in) and each '
        'plane must undo its own split (PR-1 §9, PR-2 §5)',
    )
    model = got.get('model')
    if not isinstance(model, str) or not model:
        raise AssertionError(f'{why}: the event must NAME the model it was sent to, got {model!r}')


def _want_no_metrics_elsewhere(nodes, step):
    for node_id in nodes:
        if node_id != step and _metrics_events(nodes, node_id):
            raise AssertionError(
                f'node {node_id!r} made no model call and must carry NO metrics event: a '
                'pass reports to the step that made it, never to a neighbour — the step '
                'is bound around its own dispatch and unbound after (PR-1 §2, PR-2 §3). '
                f'Got: {_metrics_events(nodes, node_id)!r}'
            )


def _check_one_pass(outputs, status):
    _want_status(status, 'done', 'a metered shaped step must still run to completion')
    _want(
        [g.get('name') for g in (outputs.get('step') or {}).get('groups') or []],
        ['auth', 'ui'],
        "the pass being metered is the real one: the step's outputs carry the parsed "
        'shape, and a metric never lands in `outputs` (it would become a binding target)',
    )
    if 'metrics' in (outputs.get('step') or {}) or 'cost_usd' in (outputs.get('step') or {}):
        raise AssertionError(f'a metric landed in outputs: {outputs.get("step")!r}')


def _nodes_one_pass(nodes):
    events = _metrics_events(nodes, 'step')
    if len(events) != 1:
        raise AssertionError(
            'ONE model pass must write exactly ONE metrics event to the step that made it. '
            'Zero means this plane did not meter the pass (the seam that reads usage was '
            'skipped or is not bound to the step); two means one call was counted twice. '
            f'Got {len(events)}: {events!r}'
        )
    _want_pass(events[0], _ONE_PASS, 'one pass')
    _want_no_metrics_elsewhere(nodes, 'step')


def _check_retry(outputs, status):
    _want_status(status, 'done', 'a shaped step whose second reply matches must succeed')
    _want(
        [g.get('name') for g in (outputs.get('step') or {}).get('groups') or []],
        ['auth', 'ui'],
        'the retry is the real one: the second reply is what the step returned',
    )


def _nodes_retry(nodes):
    events = _metrics_events(nodes, 'step')
    if len(events) != 2:
        raise AssertionError(
            'A SHAPE-MISS RETRY IS TWO PASSES AND WRITES TWO EVENTS, never one merged '
            'number: the first reply cost tokens and was thrown away, and a reader who '
            'sees one pass at the summed price cannot tell a retry from an expensive '
            f'prompt (NODE_OBSERVABILITY_PLAN Phase 1). Got {len(events)}: {events!r}'
        )
    _want_pass(events[0], _MISS, 'the pass that missed the shape')
    _want_pass(events[1], _HIT, 'the pass that honoured it')
    _want(
        sum(int(e.get('passes') or 0) for e in events),
        2,
        'the events sum to two passes — what the panel prints as "2 passes" + `retried`',
    )
    _want_no_metrics_elsewhere(nodes, 'step')


def _shaped_step_graph():
    """emit → shaped agent step → echo: a model step between two that call no model, so a
    pass reporting to the wrong step has somewhere wrong to land on either side."""
    return (
        [
            node('src', 'emit', value={'text': 'two files changed'}),
            node(
                'step',
                'agent',
                input='{{ src.value }}',
                instructions='group the changes',
                skills=SKILL,
                model='claude-haiku-4-5-20251001',
            ),
            node('sink', 'echo', input='{{ step.groups }}'),
        ],
        [edge('src', 'step'), edge('step', 'sink')],
    )


_NODES, _EDGES = _shaped_step_graph()

METRICS_CASES = [
    Case(
        name='one model pass writes one metrics event, on the step that made it and no other',
        nodes=_NODES,
        edges=_EDGES,
        skill_returns=_GROUPS_SHAPE,
        replies=(Reply(_GROUPS_JSON, _ONE_PASS),),
        check=_check_one_pass,
        check_nodes=_nodes_one_pass,
    ),
    Case(
        name='a shape-miss retry writes two metrics events, two passes, never one',
        nodes=_NODES,
        edges=_EDGES,
        skill_returns=_GROUPS_SHAPE,
        replies=(
            Reply('Sure! Here are the groups I would suggest, broadly speaking.', _MISS),
            Reply(_GROUPS_JSON, _HIT),
        ),
        check=_check_retry,
        check_nodes=_nodes_retry,
    ),
]
