"""The deterministic primitives: shaping data and deciding, with NO model call.

Split out of run_builder.py; run_builder imports TransformExec/ConditionExec back.
"""

import json

from .contracts import NodeSpec
from .workflow.executor import NodeFailure

# ════════════════════════════════════════════════════════════════════════════
# Deterministic primitives: shaping data and deciding, with NO model call.
# (WORKFLOW_PRIMITIVES_PLAN P2/P3.) (KEEP IN LOCKSTEP with
# orchestrator/workflow_engine's TransformExec/ConditionExec.)
# ════════════════════════════════════════════════════════════════════════════

# ONE comparison vocabulary, shared by `transform`'s filter and by `condition`. They were
# specified together for exactly this reason: two spellings of "is empty" that disagree
# is a bug nobody can see from the canvas.
COMPARATORS = ('empty', 'not_empty', 'equals', 'not_equals', 'gt', 'lt', 'contains', 'is_true')

TRANSFORM_OPS = ('dedupe', 'filter', 'sort', 'take', 'count', 'pick')

# "this item has no such field" — never the same thing as a field whose value IS None.
# Collapsing the two is how a filter silently keeps rows nobody meant it to keep.
_MISSING = object()


def _dig(value, path):
    """Follow a dot path into an item; `_MISSING` when any segment is absent."""
    if not path:
        return value
    for seg in str(path).split('.'):
        if isinstance(value, dict):
            if seg not in value:
                return _MISSING
            value = value[seg]
        elif isinstance(value, (list, tuple)):
            try:
                value = value[int(seg)]
            except (ValueError, IndexError):
                return _MISSING
        else:
            return _MISSING
    return value


def _short(value, limit=80):
    """A value as one short line, for a message someone has to act on."""
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    text = ' '.join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + '…'


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _is_empty(value):
    return value is _MISSING or value is None or value in ('', [], {})


def _truthy(value):
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def _compare(value, op, expected):
    """The ONE comparison. `transform`'s filter and `condition` both come here, so the
    canvas cannot mean two different things by the same word.

    An unknown comparator FAILS rather than answering False — a comparison nobody
    implemented that quietly says "no" sends every run down the same branch forever, and
    the graph looks like it is deciding.
    """
    if op not in COMPARATORS:
        raise NodeFailure(
            f'unknown comparison {op!r} — use one of: {", ".join(COMPARATORS)}', kind='infra'
        )
    if op == 'empty':
        return _is_empty(value)
    if op == 'not_empty':
        return not _is_empty(value)
    if op == 'is_true':
        if isinstance(value, str):
            return value.strip().lower() not in ('', 'false', '0', 'no', 'off')
        return value is not _MISSING and bool(value)
    if value is _MISSING:
        # A field the item does not have equals nothing and contains nothing; only
        # `not_equals` is honestly true of it.
        return op == 'not_equals'
    if op in ('equals', 'not_equals'):
        same = value == expected
        if not same:
            # The canvas stores every configured value as TEXT, so '3' has to equal 3 —
            # otherwise a filter on a number silently matches nothing.
            a, b = _number(value), _number(expected)
            same = (
                (a == b)
                if (a is not None and b is not None)
                else (str(value).strip() == str(expected).strip())
            )
        return same if op == 'equals' else not same
    if op in ('gt', 'lt'):
        a, b = _number(value), _number(expected)
        if a is None or b is None:
            a, b = str(value), str(expected)  # dates and versions still order sanely
        return a > b if op == 'gt' else a < b
    if isinstance(value, (list, tuple, dict)):
        return expected in value or str(expected) in [str(v) for v in value]
    return str(expected) in str(value)


def _items_of(inp, op):
    """The LIST a transform is about to shape — or a failure that says what arrived.

    A TRANSFORM NEVER PAPERS OVER A BAD INPUT WITH []. An empty result reads downstream
    as "there was nothing to do", which is the silent truncation this engine refuses
    everywhere else. A dict is accepted only when exactly ONE of its values is a list —
    that is the shape every step here already produces ({'items': [...]}, {'rows': [...]},
    {'findings': [...]}) — and two lists are ambiguous, so they fail rather than guess.
    """
    if isinstance(inp, list):
        return list(inp)
    if isinstance(inp, dict):
        lists = [k for k, v in inp.items() if isinstance(v, list)]
        if len(lists) == 1:
            return list(inp[lists[0]])
        # Only KEYS reach the message, never values: a node's input can hold a diff or a
        # comment body, and a failure string is persisted and rendered.
        keys = ', '.join(str(k) for k in inp) or 'none'
        if not lists:
            raise NodeFailure(
                f'transform `{op}` needs a list; its input is an object with no list in '
                f'it (keys: {keys}). Bind this node to the list you want to shape.',
                kind='infra',
            )
        raise NodeFailure(
            f'transform `{op}` needs ONE list; its input is an object holding '
            f'{len(lists)} of them ({", ".join(str(k) for k in lists)}). Bind this node '
            'to the one you meant.',
            kind='infra',
        )
    if inp is None:
        raise NodeFailure(
            f'transform `{op}` needs a list; it received nothing — this node has no '
            '`input` binding, or the step before it produced no output.',
            kind='infra',
        )
    raise NodeFailure(
        f'transform `{op}` needs a list; its input resolved to a {type(inp).__name__}. '
        'Bind this node to the list you want to shape.',
        kind='infra',
    )


class TransformExec:
    """Shape data with NO model call: dedupe · filter · sort · take · count · pick.

    ONE node type with the operation in config, never a node per operation — the lesson
    the palette already learned with agent presets, where two presets differed only in
    the words on the card. Until this existed, sorting a list on the canvas meant paying
    a model to sort it and hoping; this is free, exact and instant.

    Outputs `{'items', 'count', 'output'}`: `items` so the step after it repeats over the
    result, `count` so a condition can bind the number on its own, `output` so the run
    says what was removed rather than just showing a shorter list.
    """

    spec = NodeSpec(type='transform')

    def run(self, ctx):
        cfg = ctx.config
        op = str(cfg.get('op') or '').strip().lower()
        if op not in TRANSFORM_OPS:
            raise NodeFailure(
                f'transform needs an `op`: {op or "none"!r} is not one of '
                f'{", ".join(TRANSFORM_OPS)}',
                kind='infra',
            )
        items = _items_of(cfg.get('input'), op)
        by = str(cfg.get('by') or '').strip()
        out, line = getattr(self, '_op_' + op)(items, by, cfg)
        ctx.emit({'kind': 'transform', 'op': op, 'in': len(items), 'out': len(out), 'note': line})
        return {'items': out, 'count': len(out), 'output': line}

    def _op_dedupe(self, items, by, cfg):
        seen, out, missing = set(), [], 0
        for item in items:
            value = _dig(item, by) if by else item
            if value is _MISSING:
                # Not a crash and not a drop: every item lacking the key is ONE bucket,
                # and the count is reported. A row vanishing because it had no `id` is
                # precisely the failure this node is written against.
                missing += 1
                value = ''
            key = (
                json.dumps(value, sort_keys=True, default=str)
                if isinstance(value, (dict, list))
                else str(value)
            )
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
        gap = f'; {missing} item{"" if missing == 1 else "s"} without `{by}`' if missing else ''
        return out, (
            f'dedupe by `{by or "the whole item"}`: {len(items)} → {len(out)} '
            f'({len(items) - len(out)} removed{gap})'
        )

    def _op_filter(self, items, by, cfg):
        field = str(cfg.get('where_field') or '').strip()
        op = str(cfg.get('where_is') or '').strip().lower()
        # Validated BEFORE the loop: an empty list would otherwise never reach _compare,
        # and a graph with a broken comparison would pass its first run and fail its next.
        if op not in COMPARATORS:
            raise NodeFailure(
                f'filter needs a `where_is`: {op or "none"!r} is not one of '
                f'{", ".join(COMPARATORS)}',
                kind='infra',
            )
        expected = cfg.get('where_value')
        kept, missing = [], 0
        for item in items:
            value = _dig(item, field) if field else item
            if value is _MISSING:
                missing += 1
            if _compare(value, op, expected):
                kept.append(item)
        shown = '' if op in ('empty', 'not_empty', 'is_true') else f' {expected!r}'
        gap = f'; {missing} item{"" if missing == 1 else "s"} without `{field}`' if missing else ''
        return kept, (
            f'filter where `{field or "the item"}` {op}{shown}: {len(items)} → '
            f'{len(kept)} ({len(items) - len(kept)} dropped{gap})'
        )

    def _op_sort(self, items, by, cfg):
        if not by:
            raise NodeFailure('sort needs a `by` field to order on.', kind='infra')
        desc = _truthy(cfg.get('desc'))
        present = [i for i in items if _dig(i, by) is not _MISSING]
        absent = [i for i in items if _dig(i, by) is _MISSING]

        def key(item):
            # Numbers ahead of strings, and never a comparison BETWEEN the two: Python
            # raises on 1 < 'a', so one odd row would take the whole run down.
            value = _dig(item, by)
            num = _number(value)
            return (0, num, '') if num is not None else (1, 0.0, str(value))

        present.sort(key=key, reverse=desc)
        # Missing values stay LAST in both directions — reversing them to the top would
        # bury the rows that DO have the field, which is the whole point of sorting.
        gap = f' ({len(absent)} without `{by}`, last)' if absent else ''
        return present + absent, (
            f'sort by `{by}` {"descending" if desc else "ascending"}: {len(items)} items{gap}'
        )

    def _op_take(self, items, by, cfg):
        raw = cfg.get('limit')
        try:
            limit = int(str(raw).strip())
        except (TypeError, ValueError):
            raise NodeFailure(
                f'take needs a whole-number `limit`; got {raw!r}', kind='infra'
            ) from None
        if limit < 0:
            raise NodeFailure(f'take needs a `limit` of 0 or more; got {limit}', kind='infra')
        out = items[:limit]
        return out, f'take first {limit}: {len(items)} → {len(out)}'

    def _op_count(self, items, by, cfg):
        # The list passes through unchanged: counting is a question ABOUT data, not a
        # reason to throw it away. `count` is what the condition after this binds.
        return list(items), f'count: {len(items)} item(s)'

    def _op_pick(self, items, by, cfg):
        fields = [f.strip() for f in str(by or '').split(',') if f.strip()]
        if not fields:
            raise NodeFailure(
                'pick needs `by` to name the fields to keep, comma separated.', kind='infra'
            )
        out, missing = [], 0
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                # Picking fields off a string would hand on {} — a row emptied in silence.
                raise NodeFailure(
                    f'pick needs objects to pick fields from; item {i} is a {type(item).__name__}.',
                    kind='infra',
                )
            row, gap = {}, False
            for f in fields:
                value = _dig(item, f)
                if value is _MISSING:
                    gap = True
                    continue
                row[f.split('.')[-1]] = value
            missing += 1 if gap else 0
            out.append(row)
        note = f' ({missing} missing at least one field)' if missing else ''
        return out, f'pick `{", ".join(fields)}`: {len(out)} item(s){note}'


def _condition_value(field, inp):
    """What a condition compares, and WHICH reading of `field` produced it.

    `field` is either a binding the engine has already resolved (any type) or a dot path
    into this node's `input`. A string is tried as a path FIRST and used literally when
    the path misses, because a resolved binding that happens to be a string ('critical')
    is not a path into anything. Which reading won is reported in `output` and on the
    trace — a typo'd path comparing its own name would otherwise answer the same way
    forever, and look like a decision.
    """
    if not isinstance(field, str):
        return field, 'the bound value', 'binding'
    dug = _dig(inp, field.strip())
    if dug is not _MISSING:
        return dug, f'`{field.strip()}`', 'input'
    return field, repr(field), 'literal'


class ConditionExec:
    """Decide WITHOUT a model. Outputs `branch: 'yes' | 'no'`, which the engine's existing
    routing already follows — no new routing and no new canvas vocabulary; only the
    decider changes. Edges are labelled `yes` and `no`.

    Until this existed the canvas could branch only through an LLM `Classify` node, so
    "is this list empty" cost a model call and could be answered wrongly.

    It SAYS what it decided, in `output` and on the trace, because that line is the only
    explanation the nodes downstream of the branch it did NOT take will ever have. A run
    that legitimately took `no` is still `done`; what must never happen is a run that
    reads as "it all ran" when half of it did not.
    """

    spec = NodeSpec(type='condition')

    def run(self, ctx):
        cfg = ctx.config
        op = str(cfg.get('is') or '').strip().lower()
        field = cfg.get('field')
        if field is None or (isinstance(field, str) and not field.strip()):
            raise NodeFailure(
                'a condition needs a `field` to compare — a binding, or a dot path into '
                "this node's input.",
                kind='infra',
            )
        value, label, source = _condition_value(field, cfg.get('input'))
        hit = _compare(value, op, cfg.get('value'))  # raises on an unknown comparator
        branch = 'yes' if hit else 'no'
        shown = '' if op in ('empty', 'not_empty', 'is_true') else f' {cfg.get("value")!r}'
        # A literal prints once, not as `'bug' = bug`, and says WHY it is being read that
        # way — the reading is the one genuinely ambiguous thing a condition does, and a
        # typo'd path answering the same way forever must be visible in the run.
        head = label if source == 'literal' else f'{label} = {_short(value)}'
        note = (
            ''
            if source != 'literal'
            else f" (compared as a literal — {label} is not a field on this node's input)"
        )
        line = f'condition: {head} · {op}{shown} → {branch}{note}'
        ctx.emit(
            {
                'kind': 'condition',
                'field': label,
                'source': source,
                'is': op,
                'value': cfg.get('value'),
                'checked': value,
                'branch': branch,
                'note': line,
            }
        )
        return {'branch': branch, 'checked': value, 'output': line}
