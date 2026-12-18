"""Cloud chat's vendor rounds — `generate()`'s twin on the owned loop (P3b route B).

`api_chat_stream.generate()` drives the Anthropic tool loop; this module drives the
SAME turn — same tools, same executor over the same clone, same cap, same ceiling,
same frames — through `llm_core.providers.vendor_tools.tool_round` for a turn whose model belongs
to a proven vendor. A round is read whole before the loop sees it (a user's server streams to
us, `llm_core.providers.sse`, but no vendor's deltas reach the browser), so a round's terminal text is replayed
through `_chunk_text` exactly the way the Anthropic path replays its buffered answer;
a tool round's narration text stays in the transcript but never reaches the client,
mirroring the buffered-narration discard.

`vendor_provider` answers the serving vendor for every model but Anthropic's
(`vendor_complete.HTTP_VENDORS`); an Anthropic model takes the Anthropic path.

Shared names are read as `api.<name>` (the split-module convention), so a test that
patches `devtools.api` reaches the real call site.
"""

import json
import re
import time

from llm_core import budget, provider_target, vendor_complete, vendor_tools
from llm_core import effort as effort_mod
from llm_core.prompts import toolhelp
from llm_core.providers import base

from . import (
    api,  # noqa: F401
    chat_budget,
    chat_detach,
    provider_models,
    vendor_route,
)

# ONE wording for the at-the-cap instruction — api_chat_stream sends this same text on
# the Anthropic path, so the two loops cannot drift apart on what the cap means.
CAP_SUMMARISE_TEXT = (
    'You have reached the maximum number of tool calls. '
    'Please summarise your findings and answer the original question '
    'based on what you have gathered so far. '
    'Your answer MUST state that you ran out of searches before you finished — say what you did and did not get to look at. Do NOT report anything as absent from the repository: you searched part of it, not all of it.'
)


# What the model is told on a turn whose tools were withdrawn (`can_tool`) — said inside
# the prompt (`toolhelp._no_tools_instructions`); re-exported here for the callers that
# name it.
NO_TOOLS_NOTE = toolhelp.NO_TOOLS_NOTE

# A no-tools turn that answers with a tool call anyway. The model was told it has none;
# some still write `{"path": "calc.py"}` or an empty `<tool_code>` block, and a loop that
# returns that verbatim renders it as the answer. One nudge, then the plain sentence.
NUDGE_NO_TOOLS = (
    'That was a tool call, and this turn has no tools — nothing ran it. Answer the question '
    'in prose from what you already know, and say plainly what you would need to read.'
)
NO_TOOLS_FALLBACK = (
    'Your server answered with a tool call it cannot make: it has no tools in this chat, so '
    'it cannot read the code. Ask the question in a way that needs no file, or connect a '
    'server that supports tools.'
)
_TOOL_TAG_RE = re.compile(r'<\s*/?\s*(tool_code|tool_call|function_call|tool_use|invoke)\b', re.I)
# Any info string: a model fenced its call as ```varic-tools (measured 2026-10-17).
_FENCE_RE = re.compile(r'^```[^\n]*\n(.*?)\n```$', re.S)


def looks_like_tool_call_text(text) -> bool:
    """True when a round's whole text is a tool call written as words: a bare JSON object
    (optionally fenced), or a `<tool_code>`-style tag. Prose that merely contains a JSON
    example is not — the object must be the entire answer."""
    body = (text or '').strip()
    if not body:
        return False
    if _TOOL_TAG_RE.search(body):
        return True
    fenced = _FENCE_RE.match(body)
    if fenced:
        body = fenced.group(1).strip()
    if not (body.startswith('{') and body.endswith('}')):
        return False
    try:
        loaded = json.loads(body)
    except ValueError:
        return False
    # `{"call": …}` is the prompted sources protocol's own envelope
    # (`llm_core/sources/prompted.py`): asked for on purpose, parsed by its own reader.
    return isinstance(loaded, dict) and 'call' not in loaded


def can_tool(project, provider, workspace=None, *, model: str) -> bool:
    """Whether this turn may offer tools. False only for a project's own server that told
    the connect probe it answers a tool call in words (`tool_support: no-tools`).

    Chat offers its reader tools on every turn, so refusing such a server would refuse all
    chat on it. The tools are withdrawn instead and the turn answers without them -- what
    the Models tab already says about that server. A workflow step that selected tools
    still refuses (`agentbuilder.agent_vendor`): it asked for them."""
    return not (
        provider_target.is_per_project(provider)
        and provider_target.cannot_tool(
            vendor_route.connection(project, model, workspace)['tool_support']
        )
    )


def applies_effort(provider) -> bool:
    """Whether a turn on `provider` renders the effort a send carries. Chat offers tools on
    every turn, so this is the vendor's `tool-effort` row: where a tool round runs with no
    reasoning level, the picker draws no dial (`chat_modes.chat_effort_runtimes`) and a
    request that carries one anyway is answered without it, with a line in the log."""
    row = vendor_complete.REGISTRY.get(provider)
    return row is not None and row.can('tool-effort')


def vendor_provider(project, model: str) -> str:
    """The provider to run vendor rounds on, or '' for the Anthropic path (incl. refusal).

    THE MODEL DECIDES, and the rule — with the pin's exactly two remaining words — lives in `vendor_route.elect`, because the cloud workflow
    agent step owes the identical answer and used to give a different one (it elected from
    the PIN, which `provider_pin_error` refuses to set for a project's own server, so that
    node could never reach one). `docs/ARCHITECTURE.md` §5: shared code beats a mirror test.

    This wrapper stays because `chat_stream` reads it as `chat_vendor_rounds.vendor_provider`
    and the suite patches it there."""
    return vendor_route.elect(project, model)


def vendor_chat_model(model: str, provider: str) -> str:
    """The conversation's model when it belongs to `provider`, else that provider's mid
    tier — a Claude default (or a BYO id the catalog can't attribute) must not be handed to
    a vendor wire as-is.

    A VENDOR WITH NO TIER LADDER REFUSES INSTEAD OF SUBSTITUTING. `vendor_route.model_for`
    answers '' there, and the pre-stream 400 below is the honest end of the turn: the old
    substitution resolved to `None` for a project's own server and the round ran on no
    model at all, which is R355's silent-model-move wearing a different hat."""
    resolved = vendor_route.model_for(provider, model)
    if not resolved:
        from ninja.errors import HttpError

        who = base._who(provider)
        raise HttpError(
            400,
            f'{model} does not run on {who}, and {who} has no default to stand '
            f"in for it. Pick a model this project's server serves.",
        )
    return resolved


def vendor_target(project, provider: str, model: str = '', workspace=None):
    """`(base_url, api_key)` for this turn — the CLOUD TWIN of `chat_vendor_loop._target`.

    Both halves were wrong before this: the key was read out of `provider_keys`, where a
    project's own server never puts its token (it lives in the encrypted `endpoint` blob),
    and no `base_url` was resolved at all, so a connection that tested green was never
    dialled. `vendor_route.target` reads this plane's shape once, for every caller.

    THE PRE-STREAM 400 DISCIPLINE STAYS — same as `_resolve_anthropic_key`, and no env
    fallback: the platform's metered key is exactly what this branch must not spend.
    Picking a GPT row on a project with no OpenAI key must say so, never quietly fall back
    to Anthropic. But the "no credential" half is now a CAPABILITY read
    (`vendor_route.needs_a_key`): a server started without `--api-key` declares `keyless`
    in its registry row, and 400ing it would refuse the common case by construction.

    A `VendorRefused` from the resolver — no server connected, or an address this plane may
    not dial — is that same 400 carrying the refusal's own sentence, because it is a fact
    about the turn the user must read before a stream opens, not a mid-stream error frame.
    """
    from ninja.errors import HttpError

    try:
        # Tooled unless the server said it cannot (`can_tool`), and then `chat_stream`
        # offers none: tools handed to such a server come back as the model's own call
        # printed into the reply as JSON.
        base_url, key = vendor_route.target(
            project,
            provider,
            needs_tools=can_tool(project, provider, model=model),
            model=model,
            workspace=workspace,
        )
    except vendor_complete.VendorRefused as exc:
        raise HttpError(400, str(exc)) from exc
    if not key and vendor_route.needs_a_key(provider):
        raise HttpError(
            400,
            f'No {base._who(provider)} API key set for this '
            f'{"project" if project is not None else "workspace"}. Add one in Settings → AI providers.',
        )
    return base_url, key


def vendor_window(project, model, workspace=None):
    """The window `model` is served with on this project's server -- with no project, its
    workspace's -- else the catalog's for a hosted row, else a gateway listing's; None when
    nobody said. Every chat path's one lookup, whichever loop runs the turn."""
    return vendor_route.connection(project, model, workspace)['window'] or provider_models.context(
        model
    )


def _sent(result):
    """Every input token of a round: plain, read from the cache and written to it."""
    return result.input_tokens + (result.cache_read or 0) + (result.cache_write or 0)


def _add_cost(total, result):
    cost = getattr(result, 'cost', None)
    return None if total is None or cost is None else total + cost


def _usd(cost):
    return None if cost is None else round(cost, 8)  # the column's eight places, as metrics


def run_rounds(
    provider,
    model,
    api_key,
    messages_list,
    *,
    system,
    reader,
    base_url=None,
    window=None,
    effort='',
    tools=None,
    runtime=None,
    database=None,
    outputs=None,
    review=None,
    measured=None,
    web=None,
):
    """The tool loop, round for round the mirror of `generate()`'s.

    `base_url` points every round of this turn at the server the project connected; None
    for a vendor at a fixed address, which is the unchanged call. `window` is what the
    output budget is derived from each round (`llm_core.budget.Turn`); None is the ceiling.
    `measured` counts the answered rounds and keeps the first one's prompt (`budget.measure`).

    Yields the same SSE frames (a status per tool call, the terminal round's text as
    chunked deltas) and returns `(final_text, tokens_input, tokens_output, cost)` with usage
    SUMMED across every round (`cost` is the USD the vendor reported billing, None when any
    round did not report it) — a vendor turn's spend is all of its rounds, not the
    last one. Raises `ChatTurnCeiling` / `VendorRefused` for the caller's shared
    error-frame handler.

    `tools` is THIS TURN's tool list — the project's code tools, plus the three-tool
    sources catalog when the turn has sources (GENERAL_CHAT_SPLIT §2). It defaults to the
    code tools alone, so a caller that knows nothing about sources is unchanged. `runtime`
    is the `SourcesRuntime` those three catalog names execute against; the executor routes
    them and a server's OWN tools never enter the round."""

    tools = api.CHAT_TOOL_DEFINITIONS if tools is None else tools
    if effort and not applies_effort(provider):
        api.logger.info(
            'chat effort %r not applied: %s tool rounds run without a reasoning level',
            effort,
            provider,
        )
    per_project = provider_target.is_per_project(provider)
    turn = budget.Turn(window, system, tools, messages_list, watch=per_project)

    def _round():
        max_tokens, refusal = turn.max_tokens()
        if refusal:
            raise vendor_complete.VendorRefused(provider, budget.NO_ROOM)
        # A user's server streams: its clock is the budget's (`budget.timeout_for`), not a
        # hosted vendor's, and Stop hangs up mid-answer instead of waiting the round out.
        clock = {'timeout': budget.timeout_for(max_tokens)} if per_project else {}
        try:
            with vendor_tools.stop_on(chat_detach.stop_signal()):
                result = vendor_tools.tool_round(
                    provider,
                    model,
                    api_key,
                    messages_list,
                    tools,
                    system=system,
                    max_tokens=max_tokens,
                    base_url=base_url,
                    # The level the person chose for this conversation, validated against the
                    # catalog upstream (`_clean_effort`); '' is the model's own default.
                    effort=effort_mod.for_model(model, effort),
                    **clock,
                )
        except vendor_tools.StreamStopped:
            chat_detach.heed()
            raise
        budget.measure(measured, result)
        return result

    def _final(text):
        # The notes ride the last deltas: cut off at the limit, or a count that looks
        # fabricated (D23) — said where the person reads, never only in a log.
        for note in turn.notes():
            text = f'{text}\n\n{note}' if text else note
        return text

    count = chat_budget.CallCount()
    tokens_input = tokens_output = cost = 0
    nudged = asked_answer = False
    _turn_started = time.monotonic()
    while True:
        chat_detach.heed()
        _elapsed = time.monotonic() - _turn_started
        if _elapsed > api._chat_turn_ceiling_s():
            raise api.ChatTurnCeiling(_elapsed, count.counted)
        result = _round()
        tokens_input += _sent(result)
        tokens_output += result.output_tokens
        cost = _add_cost(cost, result)

        if not tools and not result.tool_calls and looks_like_tool_call_text(result.text):
            # A tool call in words on a turn that offered none (see NUDGE_NO_TOOLS).
            if nudged:
                turn.after(result)
                api.logger.info('chat no-tools turn answered with a tool call twice: %s', provider)
                text = _final(NO_TOOLS_FALLBACK)
                for piece in api._chunk_text(text):
                    yield f'data: {json.dumps({"delta": piece})}\n\n'
                return text, tokens_input, tokens_output, _usd(cost)
            nudged = True
            api.logger.info(
                'chat no-tools turn answered with a tool call, nudging once: %s', provider
            )
            said = {'role': 'assistant', 'content': [{'type': 'text', 'text': result.text}]}
            asked = {'role': 'user', 'content': [{'type': 'text', 'text': NUDGE_NO_TOOLS}]}
            messages_list.extend([said, asked])
            turn.after(result, said, asked)
            continue

        # ON THE CALLS, NEVER THE STOP REASON (D1). A server that hands back real
        # `tool_use` blocks under `"stop_reason": "stop"` — the OpenAI spelling many proxies
        # pass straight through — used to end the turn here: no file read, and a confident
        # answer about a repository nobody opened persisted with a cost and a done frame.
        # The other three loops always read `tool_calls`; this was the one that did not.
        if not result.tool_calls:
            if vendor_tools.wrote_nothing(result):
                # Saved, an empty answer is a chat that looks stuck: ask once, then refuse.
                if asked_answer:
                    turn.after(result)
                    raise vendor_tools.nothing_returned(provider)
                asked_answer = True
                api.logger.info('chat turn wrote nothing, asking once for the answer: %s', provider)
                turn.after(result, vendor_tools.ask_for_the_answer(messages_list))
                continue
            turn.after(result)
            text = _final(result.text)
            for piece in api._chunk_text(text):
                yield f'data: {json.dumps({"delta": piece})}\n\n'
            return text, tokens_input, tokens_output, _usd(cost)

        messages_list.append(vendor_tools.assistant_blocks(result))

        if count.spent:
            # Cap reached: execute this round's tools, then one summarise round.
            reader.prefetch([(c['name'], c['input']) for c in result.tool_calls])
            cap_results = []
            for call in result.tool_calls:
                yield f'data: {json.dumps({"status": api._tool_status_text(call["name"], call["input"])})}\n\n'
                cap_results.append(
                    (
                        call['id'],
                        api._execute_tool(
                            call['name'],
                            call['input'],
                            reader=reader,
                            runtime=runtime,
                            database=database,
                            outputs=outputs,
                            review=review,
                            web=web,
                        ),
                    )
                )
            cap_message = vendor_tools.tool_results_message(cap_results)
            cap_message['content'].append({'type': 'text', 'text': count.summarise_text()})
            messages_list.append(cap_message)
            turn.after(result, messages_list[-2], messages_list[-1])
            final = _round()
            tokens_input += _sent(final)
            tokens_output += final.output_tokens
            cost = _add_cost(cost, final)
            turn.after(final)
            if vendor_tools.wrote_nothing(final):
                raise vendor_tools.nothing_returned(provider)
            text = _final(final.text)
            for piece in api._chunk_text(text):
                yield f'data: {json.dumps({"delta": piece})}\n\n'
            return text, tokens_input, tokens_output, _usd(cost)

        # Normal tool round: emit status events, execute tools, loop.
        reader.prefetch([(c['name'], c['input']) for c in result.tool_calls])
        tool_results = []
        for call in result.tool_calls:
            yield f'data: {json.dumps({"status": api._tool_status_text(call["name"], call["input"])})}\n\n'
            tool_results.append(
                (
                    call['id'],
                    api._execute_tool(
                        call['name'],
                        call['input'],
                        reader=reader,
                        runtime=runtime,
                        database=database,
                        outputs=outputs,
                        review=review,
                        web=web,
                    ),
                )
            )
            count.add(tool_results[-1][1])
        messages_list.append(vendor_tools.tool_results_message(tool_results))
        turn.after(result, messages_list[-2], messages_list[-1])
