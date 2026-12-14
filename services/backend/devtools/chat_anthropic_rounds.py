"""The Anthropic tool loop of one streamed chat turn -- lifted out of `api/chat_stream.py`.

A generator: it yields the turn's SSE frames and RETURNS `(final_text, tokens_in, tokens_out,
cost)`. Every shared name is read as `api.<name>` / `vendor_http.<name>`, never by value, so a
test that patches it there reaches this call site.
"""

import json
import time

from llm_core import budget
from llm_core.providers.base import refuse_sdk

from . import api, chat_budget, chat_detach, chat_usage
from .credresolve import anthropic_client


def failure_text(exc, anthropic_source) -> str:
    """The sentence a failed turn ends on.

    A REFUSAL WE CAN NAME BEATS THE VENDOR'S OWN SENTENCE. Reaching into `exc.body` yields
    Anthropic's wording verbatim, and for a dead key that is "API key is invalid." — which
    never says WHICH key, so a reader cannot tell whether to replace this project's credential
    or tell an operator the shared one is revoked. `refuse_sdk` returns None for anything it
    cannot name confidently, and then the vendor's own text is still the best we have."""
    refusal = refuse_sdk('anthropic', exc, source=anthropic_source)
    if refusal is not None:
        return str(refusal)
    try:
        return exc.body['error']['message']  # type: ignore[attr-defined]
    except Exception:
        return str(exc) or 'AI service error'


def run_rounds(
    anthropic_key,
    stream_model,
    messages_list,
    *,
    system_block,
    turn_tools,
    effort_kwargs,
    reader,
    runtime,
    databases,
    outputs,
    review,
    measured=None,
    web=None,
):
    """`measured` counts the answered rounds and keeps the first one's prompt (`budget.measure`)."""
    chunks = []
    client = anthropic_client(anthropic_key)
    count = chat_budget.CallCount()
    spent = chat_usage.TurnUsage()
    _turn_started = time.monotonic()
    while True:
        chat_detach.heed()
        _elapsed = time.monotonic() - _turn_started
        if _elapsed > api._chat_turn_ceiling_s():
            raise api.ChatTurnCeiling(_elapsed, count.counted)
        # Buffer this round's text instead of streaming it live. If the
        # round ends in a tool call, its text is narration ("Let me
        # read…") and is discarded — only the status pill is shown. The
        # real answer arrives in the final round (stop_reason != tool_use)
        # and is replayed in small chunks below. This prevents the
        # blink/flash of narration text appearing then being wiped.
        round_buffer = []
        with client.messages.stream(
            model=stream_model,
            max_tokens=8192,
            system=system_block,
            messages=messages_list,
            tools=turn_tools,
            **effort_kwargs,
        ) as stream:
            for text in stream.text_stream:
                round_buffer.append(text)
            response = stream.get_final_message()
        spent.add(response)
        budget.measure(measured, response)

        if response.stop_reason != 'tool_use':
            # Final round — this text is the answer. Replay it in chunks.
            final_text = ''.join(round_buffer)
            chunks.append(final_text)
            for piece in api._chunk_text(final_text):
                yield f'data: {json.dumps({"delta": piece})}\n\n'
            break

        # Tool round: discard the buffered narration, keep status only.
        tool_use_blocks = [b for b in response.content if b.type == 'tool_use']
        messages_list.append({'role': 'assistant', 'content': response.content})

        if count.spent:
            # Cap reached: execute this round's tools then ask Claude to summarise.
            reader.prefetch([(b.name, b.input) for b in tool_use_blocks])
            cap_results = []
            for block in tool_use_blocks:
                yield f'data: {json.dumps({"status": api._tool_status_text(block.name, block.input)})}\n\n'
                cap_results.append(
                    {
                        'type': 'tool_result',
                        'tool_use_id': block.id,
                        'content': api._execute_tool(
                            block.name,
                            block.input,
                            reader=reader,
                            runtime=runtime,
                            database=databases,
                            outputs=outputs,
                            review=review,
                            web=web,
                        ),
                    }
                )
            cap_results.append({'type': 'text', 'text': count.summarise_text()})
            messages_list.append({'role': 'user', 'content': cap_results})
            # Buffer the final summary answer, then replay in chunks.
            summary_buffer = []
            with client.messages.stream(
                model=stream_model,
                max_tokens=8192,
                system=system_block,
                messages=messages_list,
                tools=turn_tools,
                **effort_kwargs,
            ) as final_stream:
                for text in final_stream.text_stream:
                    summary_buffer.append(text)
                final = final_stream.get_final_message()
                spent.add(final)
                budget.measure(measured, final)
            summary_text = ''.join(summary_buffer)
            chunks.append(summary_text)
            for piece in api._chunk_text(summary_text):
                yield f'data: {json.dumps({"delta": piece})}\n\n'
            break

        # Normal tool round: emit status events, execute tools, loop.
        reader.prefetch([(b.name, b.input) for b in tool_use_blocks])
        tool_results = []
        for block in tool_use_blocks:
            yield f'data: {json.dumps({"status": api._tool_status_text(block.name, block.input)})}\n\n'
            tool_results.append(
                {
                    'type': 'tool_result',
                    'tool_use_id': block.id,
                    'content': api._execute_tool(
                        block.name,
                        block.input,
                        reader=reader,
                        runtime=runtime,
                        database=databases,
                        outputs=outputs,
                        review=review,
                        web=web,
                    ),
                }
            )
            count.add(tool_results[-1]['content'])
        messages_list.append({'role': 'user', 'content': tool_results})

    # Every round of the turn (absent usage degrades to None).
    tokens_input, tokens_output, key_cost = spent.totals(stream_model)
    return ''.join(chunks), tokens_input, tokens_output, key_cost
