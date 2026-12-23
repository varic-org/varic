"""The workflow agent node on every vendor but Anthropic's.

The SAME agent-step prompts run through the owned tool-round engine
(`llm_core.providers.vendor_tools`) when the step selected tools, or one
`vendor_complete.complete` when it did not, against the vendor the step's model belongs to
(`utility_llm.route` elects it), on that vendor's OWN credential.
"""

from devtools import provider_models, vendor_route
from llm_core import budget, provider_target, vendor_complete, vendor_tools
from llm_core import effort as effort_mod
from llm_core.providers import base

from . import metrics
from .agent_tools import MAX_TOOL_CALLS_PER_STEP, _calls

#: The dark launch's surface key — the SAME key the local twin reads
#: (`orchestrator.workflow_vendor._SURFACE`), so one flip lights the step on both planes.
_SURFACE = 'agent'
# The output budget is DERIVED (`llm_core.budget`) from the window the connect measured for
# the step's model and the prompt on the wire. The 1500 that sat here — llm._run_agent's
# number, spent by the vendor twin too — was 1% of what the hosted vendors allow and below
# what a thinking model spends before its first word (plan §8.4).


def run_agent(
    project,
    provider,
    model,
    instructions,
    skill_bodies,
    data,
    *,
    system_extra='',
    user_extra='',
    tools=None,
):
    """The vendor twin of `llm._run_agent` -> final text, or VendorRefused for the
    caller to fail the node with (B5/R251 — refusals are never guessed around).
    Prompt words KEEP IN LOCKSTEP with `llm._run_agent` — the same-words rule
    `_classify_prompts` holds for the classify pair.

    `tools` is the step's `agent_tools._Runtime` (catalog tools beside the owned sources
    runtime, OWNED_MCP_CLIENT §2), or None. A step with sources and no catalog tools still
    runs the loop: the sources are tools too.

    A step that answered is remembered for the picker's "Used before" (a gateway's models)."""
    out = _run(
        project, provider, model, instructions, skill_bodies, data, system_extra, user_extra, tools
    )
    provider_models.record_stored(getattr(project, 'workspace', None), model)
    return out


def _run(
    project, provider, model, instructions, skill_bodies, data, system_extra, user_extra, tools
):
    system = (
        'You are an autonomous agent step inside a workflow. Apply the SKILLS '
        'and INSTRUCTION to the DATA and produce a clear, actionable result.'
    )
    if skill_bodies:
        system += '\n\nSKILLS:\n' + '\n\n'.join(skill_bodies)
    if system_extra:
        system += '\n\n' + system_extra
    text = f'INSTRUCTION:\n{instructions or "Process the data."}\n\nDATA:\n{data}'
    if user_extra:
        text += user_extra
    # The address AND the credential in one read (`vendor_route.target`): a fixed-address
    # vendor gets `(None, its key)` — the byte-identical call — and a project's own server
    # gets its URL and the token from the connection, or a `VendorRefused` the caller
    # already turns into a failed node.
    #
    # `needs_tools` is read off what this step will actually put on the wire, ONE line above
    # the branch that uses it, so the two can never disagree. A server that answers a tool
    # call in prose (`no-tools`) refuses here rather than running the loop, spending a turn
    # and reporting success with `tool_calls: []`; the tool-free leg below is untouched by
    # it, because a step that asks for nothing loses nothing.
    tooled = tools is not None and bool(tools.schemas())
    base_url, api_key = vendor_route.target(project, provider, needs_tools=tooled, model=model)
    window = vendor_route.connection(project, model)['window']
    if not tooled:
        max_tokens, refusal = budget.budget_for(window, budget.estimate(system, text))
        if refusal:
            raise vendor_complete.VendorRefused(provider, budget.NO_ROOM)
        result = vendor_complete.complete(
            provider,
            model,
            api_key,
            text,
            system=system,
            max_tokens=max_tokens,
            base_url=base_url,
            effort=effort_mod.for_surface(_SURFACE, model),
            **_clock(provider, max_tokens),
        )
        usage = metrics.Usage()
        usage.add_counts(
            result.input_tokens,
            result.output_tokens,
            result.cache_read,
            result.cache_write,
            getattr(result, 'cost', None),
        )
        metrics.emit(usage.event(model, provider=provider))
        out = (result.text or '').strip()
        if not out:
            raise vendor_complete.VendorRefused(
                provider, budget.NOTHING_RETURNED.format(who=base._who(provider))
            )
        return f'{out}\n\n{budget.CUT_OFF}' if budget.exhausted(result.stop_reason) else out
    return _tool_loop(provider, model, api_key, system, text, tools, base_url, window)


def _clock(provider, max_tokens):
    """A user's server streams under the budget's clock (`budget.timeout_for`); a hosted
    vendor keeps the facade's."""
    return (
        {'timeout': budget.timeout_for(max_tokens)}
        if provider_target.is_per_project(provider)
        else {}
    )


def _tool_loop(provider, model, api_key, system, text, runtime, base_url=None, window=None):
    """The vendor twin of `agent_tools._tool_loop` and of the local
    `workflow_vendor.llm_text_with_tools`: the runtime (a `Composite`) offers the catalog
    and the sources, routes every call by membership and withdraws each family at its own
    ceiling, reported once. No `tool_choice: none` exists across the HTTP wires, so when
    BOTH families are withdrawn the nudge is spoken, riding WITH the last tool results
    (one message — google tolerates no two consecutive user turns), and the nudged round
    is the LAST round whatever the model asks for: a model that still calls tools after
    the budget is spent is stopped, not indulged."""
    usage = metrics.Usage()
    with metrics.stoppable(usage, model, lambda: _calls(runtime), provider):
        return _rounds(provider, model, api_key, system, text, runtime, base_url, window, usage)


def _rounds(provider, model, api_key, system, text, runtime, base_url, window, usage):
    messages = [{'role': 'user', 'content': text}]
    turn = budget.Turn(
        window, system, runtime.schemas(), messages, watch=provider_target.is_per_project(provider)
    )
    usage = metrics.Usage()
    # Rounds are bounded the way the local twin's are: the catalog cap plus the forced
    # wrap-up, plus the sources' own cap when the step carries any. A model that keeps
    # naming tools this step does not have stops here rather than spinning.
    rounds = MAX_TOOL_CALLS_PER_STEP + 2
    if runtime.sources is not None:
        rounds += runtime.sources.call_cap
    nudged = asked_answer = False
    while rounds:
        vendor_tools.check_stop(provider)
        rounds -= 1
        max_tokens, refusal = turn.max_tokens()
        if refusal:
            raise vendor_complete.VendorRefused(provider, budget.NO_ROOM)
        result = vendor_tools.tool_round(
            provider,
            model,
            api_key,
            messages,
            runtime.schemas(),
            system=system,
            max_tokens=max_tokens,
            base_url=base_url,
            effort=effort_mod.for_surface(_SURFACE, model),
            **_clock(provider, max_tokens),
        )
        usage.add_counts(
            result.input_tokens,
            result.output_tokens,
            result.cache_read,
            result.cache_write,
            getattr(result, 'cost', None),
        )
        # A vendor that refused ONE tool's schema and answered without it: that tool
        # leaves the offer for good, reported once — the step goes on (R337's rule).
        for name, reason in result.withdrawn:
            runtime.withdraw(name, reason)
        if vendor_tools.wrote_nothing(result) and not asked_answer:
            asked_answer, rounds = True, rounds + 1
            turn.after(result, vendor_tools.ask_for_the_answer(messages))
            continue
        if not result.tool_calls or nudged:
            turn.after(result)
            break
        messages.append(vendor_tools.assistant_blocks(result))
        results = [
            (call['id'], runtime.call(call['name'], call['input'])[0]) for call in result.tool_calls
        ]
        msg = vendor_tools.tool_results_message(results)
        if runtime.exhausted:
            nudged = True
            msg['content'].append(
                {
                    'type': 'text',
                    'text': 'The tool budget for this step is spent. '
                    'Answer now with what you have — do not call more tools.',
                }
            )
        messages.append(msg)
        turn.after(result, messages[-2], messages[-1])
    metrics.emit(usage.event(model, calls=_calls(runtime), provider=provider))
    text = (result.text or '').strip()
    if not text:
        # Tools ran, but a step that writes nothing is not done — its output is the text.
        raise vendor_tools.nothing_returned(provider)
    for note in turn.notes():
        text = f'{text}\n\n{note}' if text else note
    return text
