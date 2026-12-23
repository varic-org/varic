"""What every model pass costs, written where the run can read it back (R334).

THE NUMBERS WERE ALWAYS THERE. Every Anthropic response carries `usage`; until this
module nothing in `agentbuilder/` read it, `NodeRun.cost_usd` was None on every run, and
"which run cost how much" was unanswerable after three uat runs burned real credit.
This is the cloud capture: one `{'kind': 'metrics'}`
trace event per PASS, the runner's vocabulary (`services/runner/main.py`), summed into the
node's row at node end and rolled up into the run.

IN `trace`, NEVER IN `outputs`. `outputs` is what downstream `{{ }}` binds; a metric that
landed there would become a binding target by accident.

A PASS IS ONE CALL TO THE MODEL LAYER, however many round trips it takes — a tool loop is
one pass with several API calls. A shape-miss retry is a
second pass and writes a second event: two passes are never merged into one number.

NEVER A CONFIDENT ZERO. A count the response did not report is None, a price the seam does
not know is None, and a sum with a None term is None. `0` means the API said zero.

HOW A CALL SITE FINDS ITS STEP. Three of the six call sites (`llm._llm_classify`,
`llm._run_agent` free-form, `llm._llm_classify_items`) receive no NodeContext and the
executor that owns one has three lines of headroom, so the step is BOUND around
`executor.run(ctx)` (`capturing`) and every model call reports to whatever step is bound.
Unbound — a call outside any step — has nowhere to write and writes nothing.

FAKED-MODEL CAVEAT (docs/BUILDING_SMART_FEATURES.md R1): the suite proves the layout —
event written, summed, serialized — with fakes that carry the counts a real response is
documented to carry. Whether the price map matches the invoice is proven on uat, not here.
"""

import contextvars
from contextlib import contextmanager
from decimal import Decimal

from llm_core.catalog import pricing
from llm_core.providers.sse import StreamStopped

KIND = 'metrics'
TOKEN_FIELDS = ('input_tokens', 'cache_read', 'cache_write', 'output_tokens')

#: Our name -> the SDK's `Usage` attribute. `input_tokens` on Anthropic EXCLUDES the two
#: cache counts, so the headline is the sum of all four.
_USAGE_ATTRS = {
    'input_tokens': 'input_tokens',
    'cache_read': 'cache_read_input_tokens',
    'cache_write': 'cache_creation_input_tokens',
    'output_tokens': 'output_tokens',
}

_bound = contextvars.ContextVar('agentbuilder.metrics.step', default=None)


@contextmanager
def capturing(ctx):
    """Bind `ctx` as the step every model call inside reports to."""
    token = _bound.set(ctx)
    try:
        yield
    finally:
        _bound.reset(token)


def emit(event):
    """Write one trace event to the bound step, if any."""
    ctx = _bound.get()
    if ctx is not None:
        ctx.emit(event)


def _count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def usage_of(resp):
    """The four counts one response reports, each None where it reported nothing."""
    usage = getattr(resp, 'usage', None)
    return {k: _count(getattr(usage, attr, None)) for k, attr in _USAGE_ATTRS.items()}


def _add(a, b):
    """Sum two count dicts field-wise; a None on either side makes that field None."""
    return {k: (a[k] + b[k]) if (a[k] is not None and b[k] is not None) else None for k in a}


def cost_usd(model, tokens, provider=''):
    """Dollars for one pass from the one price seam, or None when the seam does not know
    the model or the response did not report its tokens.

    The seam's `cached_input_tokens` / `cache_write_tokens` are SUBSETS of its
    `input_tokens` (the codex shape), so Anthropic's three disjoint input counts are
    summed and the read and written portions named — the seam bills a read at 0.1x and a
    write at 1.25x, as the invoice does.
    """
    if tokens['input_tokens'] is None or tokens['output_tokens'] is None:
        return None
    read, write = tokens['cache_read'] or 0, tokens['cache_write'] or 0
    cost = pricing.compute_cost_usd(
        model,
        tokens['input_tokens'] + read + write,
        tokens['output_tokens'],
        cached_input_tokens=read,
        cache_write_tokens=write,
        provider=provider,
    )
    return None if cost is None else float(round(cost, 8))


class Usage:
    """One pass's accumulator: every round trip's counts summed, and how many there were."""

    def __init__(self):
        self.round_trips = 0
        self.tokens = None  # nothing reported yet
        self.billed = 0  # USD the vendor reported billing, summed; None once a round did not

    def add(self, resp):
        self.round_trips += 1
        self.billed = None
        got = usage_of(resp)
        self.tokens = got if self.tokens is None else _add(self.tokens, got)

    def add_counts(self, input_tokens, output_tokens, cache_read=None, cache_write=None, cost=None):
        """The vendor path's counts: the two every wire reports, the two cache counts the
        anthropic wire reports (None on a wire that has none — never a zero), and the USD a
        wire reports it billed (`result.cost`; None when it did not say)."""
        self.round_trips += 1
        self.billed = None if self.billed is None or cost is None else self.billed + cost
        got = {
            'input_tokens': _count(input_tokens),
            'cache_read': _count(cache_read),
            'cache_write': _count(cache_write),
            'output_tokens': _count(output_tokens),
        }
        self.tokens = got if self.tokens is None else _add(self.tokens, got)

    def event(self, model, calls=0, provider=''):
        """The pass's trace event. `turns` is how many times the model was asked (the
        runner's word for it); `calls` is what the pass called BESIDES the model — tool
        reads and source calls — and is what the panel prints as "N calls".
        They were one number for a day, and a bare single-turn step then read as having
        made "1 call" to nothing."""
        tokens = self.tokens or dict.fromkeys(TOKEN_FIELDS)
        cost = cost_usd(model, tokens, provider)
        if cost is None and self.round_trips and self.billed is not None:
            cost = float(round(self.billed, 8))  # no catalog price: what the vendor billed
        return {
            'kind': KIND,
            'passes': 1,
            'turns': self.round_trips,
            'calls': calls,
            'model': model,
            **tokens,
            'cost_usd': cost,
        }


@contextmanager
def stoppable(usage, model, calls=lambda: 0, provider=''):
    """A pass a Stop may leave mid-call: what it had counted, with whatever the stopped
    call's stream reported, is written to the step before the stop goes on."""
    try:
        yield
    except StreamStopped as stopped:
        if stopped.spent is not None:
            usage.add(stopped.spent)
        if usage.round_trips:
            emit(usage.event(model, calls=calls(), provider=provider))
        raise


def one_pass(send, client, model, **kwargs):
    """A single-call site: one response from `send` (`vendor_http.create_message` or
    `stream_message`) is the whole pass."""
    usage = Usage()
    with stoppable(usage, model):
        resp = send(client, model=model, **kwargs)
    usage.add(resp)
    emit(usage.event(model))
    return resp


def summarize(trace):
    """The node's `metrics` — every pass summed — or None when the step made no model
    call. Null, never zeros: an action step did not spend nothing, it spent nothing
    MEASURABLE HERE, and the row must not read like a free model call."""
    events = [e for e in (trace or []) if isinstance(e, dict) and e.get('kind') == KIND]
    if not events:
        return None
    tokens = dict.fromkeys(TOKEN_FIELDS, 0)
    cost = 0.0
    for e in events:
        tokens = _add(tokens, {k: _count(e.get(k)) for k in TOKEN_FIELDS})
        cost = (
            (cost + e['cost_usd']) if (cost is not None and e.get('cost_usd') is not None) else None
        )
    models = list(dict.fromkeys(e.get('model') for e in events if e.get('model')))
    return {
        'passes': sum(int(e.get('passes') or 0) for e in events),
        'turns': sum(int(e.get('turns') or 0) for e in events),
        'calls': sum(int(e.get('calls') or 0) for e in events),
        **tokens,
        'model': ', '.join(models),
        'cost_usd': None if cost is None else round(cost, 8),
    }


def run_total(run, this_node=None, this_trace=None):
    """The run's model spend: every step that made a model call, summed — and None the
    moment ANY of them could not be priced. The first version summed the priced steps and
    called it the total, which is a confident under-count: a step on a model the seam
    does not know, or a response that reported no usage, simply vanished from the bill.
    `this_node`/`this_trace` let the step being settled count before its row is saved.

    EIGHT PLACES, like the node sums and the columns (`settle` quantizes to the same eight):
    a gateway bills micro-costs (3.15e-06), and four places stored them as 0.0000. Served
    from a four-place column, a one-step run once read `0.0016` on cloud and `0.00163`
    locally (PR-2 §7)."""
    total, spent = Decimal('0'), False
    rows = run.node_runs.all() if this_node is None else run.node_runs.exclude(id=this_node.id)
    traces = [nr.trace for nr in rows]
    if this_trace is not None:
        traces.append(this_trace)
    for trace in traces:
        summed = summarize(trace)
        if summed is None:
            continue
        if summed['cost_usd'] is None:
            return None
        total += Decimal(str(summed['cost_usd']))
        spent = True
    # None, not 0, when NO step made a model call — the local plane's rule, and the wire
    # serves this directly since the parity PR: a run of Slack replies is not a free model
    # call, it is a run that made none, and `$0.000` would say the former.
    return total if spent else None


_PLACES = Decimal('0.00000001')  # the cost columns' decimal_places=8


def settle(node_run, trace):
    """Node end, on every exit path (a failed step still spent money): the trace goes on
    the row, the step's summed spend goes in its `cost_usd` column, and the run's column
    becomes `run_total`. Called BEFORE the row is saved, so this step's trace is passed in."""
    node_run.trace = trace
    summed = summarize(trace)
    cost = None if summed is None else summed['cost_usd']
    node_run.cost_usd = None if cost is None else Decimal(str(cost)).quantize(_PLACES)
    if summed is None:
        return  # no model call here: the run's total is whatever the other steps made it
    total = run_total(node_run.run, this_node=node_run, this_trace=trace)
    node_run.run.cost_usd = None if total is None else total.quantize(_PLACES)
    type(node_run.run).objects.filter(id=node_run.run_id).update(cost_usd=node_run.run.cost_usd)
