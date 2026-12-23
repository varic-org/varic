"""The tool-use machinery for a cloud agent step: what tools it may call, the
runtime that executes them, and the Anthropic loop that drives the conversation.

THERE IS NO CHECKOUT ON THIS PLANE — every tool here is served through the project's
GitHub connector. Split out of run_builder.py; the executors import it back.
"""

from llm_core import budget, vendor_http, vendor_tools
from llm_core.sources import Composite

from . import metrics, tool_catalog

# Re-exported: the tool BODIES live one file over (agent_tools_repo), but several
# `exec_*` modules and their suites import these two names from HERE and the split is
# not a reason for any of them to move.
from .agent_tools_repo import (  # noqa: F401
    _TOOL_FILE_LIMIT,
    _AgentTools,
    _safe_tool_arg,
)


def _reply_text(resp):
    return ''.join(b.text for b in resp.content if getattr(b, 'type', '') == 'text').strip()


def _finish(resp, usage, model, runtime):
    """The pass is over: write its numbers, hand back its text. `calls` is the step's
    own catalog reads plus every source call the owned runtime made."""
    metrics.emit(usage.event(model, calls=_calls(runtime)))
    return _reply_text(resp)


def _calls(runtime):
    """What a pass called BESIDES the model: catalog reads and source calls."""
    sourced = runtime.sources.report()['calls'] if runtime.sources is not None else 0
    return runtime.step_calls + sourced


# How many tool calls ONE agent step may make. A model that keeps reading files must hit a
# ceiling or a single step can spend the project's key without bound. The ceiling is
# REPORTED, never silently applied — same contract as the repeat cap
# (workflow/executor.MAX_ITEMS_PER_STEP → the `repeat_capped` trace event).
#
# READ FROM THE PINNED CATALOG, not declared here. Two planes each holding their own `12`
# agree until one of them is edited, and then the same graph reads a different number of
# files depending on where it runs — while the step's own summary of what it managed to
# read is true on one plane and wrong on the other.
MAX_TOOL_CALLS_PER_STEP = tool_catalog.MAX_TOOL_CALLS_PER_STEP

# The output budget is DERIVED (`llm_core.budget`): the catalog's window for this hosted
# model and the prompt on the wire. The 4000-with-sources / 1500-otherwise pair that sat
# here was 3% and 1% of what the vendor allows (plan §3, D8).


def _tool_schemas(tool_ids):
    """Anthropic tool definitions for catalog ids this plane can actually execute.

    BOTH the description and the input schema come from the pinned catalog. The schema
    used to be declared here, which meant the byte-pin caught a tool present on one plane
    and absent on the other but NOT the worse case — both planes shipping `read_file` with
    different argument names. That is two tools wearing one name, and it would surface as
    a model whose calls work in the desktop app and silently error in the cloud.

    A catalog entry this runtime cannot execute is skipped rather than advertised: offering
    a tool that always errors is worse than not having it."""
    return [
        {'name': t['id'], 'description': t['summary'], 'input_schema': t['input_schema']}
        for t in tool_catalog.TOOLS
        if t['id'] in tool_ids and t['id'] in _EXECUTABLE_HERE
    ]


#: Catalog ids this plane has a body for. The catalog is the contract; this is the subset
#: this runtime implements today. `list_files` is here rather than in the local plane's
#: gift because this is the plane with NO CHECKOUT — a step here cannot fall back on grep,
#: so being unable to see the tree was total.
_EXECUTABLE_HERE = {'read_file', 'list_files'}


class _Runtime(Composite):
    """The runtime BOTH cloud loops are handed: this plane's catalog tools (`_AgentTools`,
    or None when the step selected none) beside the step's owned sources runtime (or
    None), routed by membership — the plan's `Composite`, plus the trace context the
    Anthropic loop emits through.

    Both loops pass `catalog_cap=MAX_TOOL_CALLS_PER_STEP`: the composite withdraws the
    catalog at the cap, reports `tools_capped` once, and REFUSES a catalog call the model
    names past it. The Anthropic loop below adds `tool_choice: none` on top when no
    source tool is live, so the request a pre-sources step sends is byte-identical."""

    def __init__(self, project, github, ctx, tool_ids, sources=None):
        catalog = _AgentTools(project, github, ctx, tool_ids) if tool_ids else None
        super().__init__(catalog, sources, ctx.emit, catalog_cap=MAX_TOOL_CALLS_PER_STEP)
        self.ctx = ctx


def _tool_loop(client, model, system, content, runtime):
    """The Anthropic tool-use loop: offer the tools, execute what the model asks for, feed
    the results back, repeat until it answers in text.

    THE CATALOG CAP BITES IN THE RUNTIME. Once `MAX_TOOL_CALLS_PER_STEP` catalog calls
    have run, the composite withdraws the catalog from the next offer, reports
    `tools_capped` once (exactly like `repeat_capped`; never quietly) and refuses a
    catalog call the model still names. A capped reader may still ask its sources (§4);
    with no source tool live the turn is made with `tool_choice: none` over today's exact
    offer, so the model still sees every result it has collected and must now write its
    answer — the step COMPLETES with a real output instead of being cut off or spinning.

    THE LOOP IS BOUNDED, the vendor loop's rule: catalog cap + source cap + 2 rounds. No
    family counts a name it does not own, so a model that keeps naming tools this step
    does not have stops here rather than spinning.

    `runtime` is a `_Runtime`. Its sources are the OWNED client's tools: they ride in
    `tools=` beside the catalog and are executed through `runtime.call` like any other
    tool, and the runtime counts, caps, withdraws and reports its own calls. The Anthropic
    SDK client is an HTTP client for `messages.stream` and nothing more (D2) — no vendor
    dials a source on this step's behalf (`test_no_vendor_mcp_client.py`, R336).

    A STOP ENDS IT between rounds and mid-answer (`vendor_tools.stop_on`).
    """
    usage = metrics.Usage()
    with metrics.stoppable(usage, model, lambda: _calls(runtime)):
        return _rounds(client, model, system, content, runtime, usage)


def _rounds(client, model, system, content, runtime, usage):
    messages = [{'role': 'user', 'content': content}]
    sourced = runtime.sources is not None
    rounds = MAX_TOOL_CALLS_PER_STEP + 2 + (runtime.sources.call_cap if sourced else 0)
    offered = None
    for _ in range(rounds):
        vendor_tools.check_stop('anthropic')
        capped = runtime.step_calls >= MAX_TOOL_CALLS_PER_STEP
        # The composite withdraws the catalog at the cap (reporting it once). A capped
        # step with live source tools keeps asking THEM — the sources stay, no
        # `tool_choice` is forced. With none live the round CLOSES the step: the offer is
        # the PREVIOUS round's exact list under `tool_choice: none` — never the catalog
        # list from before it was withdrawn, which would be a third distinct prefix.
        schemas = runtime.schemas()
        closing = capped and not schemas
        if closing:
            schemas = offered
        offered = schemas
        # THE PREFIX IS CACHED (R338). Every round re-sends the system prompt and the whole
        # tool list; both carry a breakpoint (`cached_prefix`) and the top-level automatic
        # one follows the transcript, so round two onward READS them at a tenth of the
        # price. `system` never changes inside a step and the offer is the same list in the
        # same order until a family is withdrawn — the one round after a withdrawal
        # re-warms the cache, then it holds again. The closing round reads the prefix and
        # returns, so it carries no automatic breakpoint: a write of the whole transcript
        # nothing would read back. Verified where it counts: the pass's `metrics` row
        # carries `cache_read` / `cache_write` straight from the response.
        tail = {} if closing else {'cache_control': dict(vendor_http.CACHE_CONTROL)}
        max_tokens, _ = budget.budget_for(
            budget.window_for(model), budget.estimate(system, schemas, messages)
        )
        resp = vendor_http.create_message(
            client,
            model=model,
            max_tokens=max_tokens,
            timeout=vendor_http.LONG_REQUEST_TIMEOUT_S,
            messages=messages,
            **tail,
            **vendor_http.cached_prefix(system, schemas),
            **({'tool_choice': {'type': 'none'}} if closing else {}),
        )
        usage.add(resp)
        if getattr(resp, 'stop_reason', '') != 'tool_use':
            return _finish(resp, usage, model, runtime)
        if closing:
            # `tool_choice: none` makes this unreachable on the real API. If a provider
            # ever asks anyway, the budget is spent: STOP. Trusting the provider alone to
            # hold the ceiling would make the cap advisory, which is not a cap.
            return _finish(resp, usage, model, runtime)
        messages.append({'role': 'assistant', 'content': resp.content})
        results = []
        for block in resp.content:
            if getattr(block, 'type', '') != 'tool_use':
                continue
            text, is_error = runtime.call(block.name, block.input)
            results.append(
                {
                    'type': 'tool_result',
                    'tool_use_id': block.id,
                    'content': text,
                    **({'is_error': True} if is_error else {}),
                }
            )
        if not results:
            # `tool_use` with no tool_use block would loop forever. Cannot happen; refuse
            # to hang if it ever does.
            return _finish(resp, usage, model, runtime)
        messages.append({'role': 'user', 'content': results})
    # The round bound: the model asked for tools on every round it was given. Stop, with
    # what the last turn said — never a silent spin.
    return _finish(resp, usage, model, runtime)
