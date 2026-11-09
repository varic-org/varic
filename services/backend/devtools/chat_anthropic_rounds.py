"""The Anthropic tool loop of one streamed chat turn -- lifted out of `api/chat_stream.py`.

A generator: it yields the turn's SSE frames and RETURNS `(final_text, tokens_in, tokens_out,
cost)`. Every shared name is read as `api.<name>` / `vendor_http.<name>`, never by value, so a
test that patches it there reaches this call site.
"""

import json
import time

from . import api, chat_detach, chat_usage, chat_vendor_rounds
from .credresolve import anthropic_client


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
):
    chunks = []
    client = anthropic_client(anthropic_key)
    tool_call_count = 0
    spent = chat_usage.TurnUsage()
    _turn_started = time.monotonic()
    while True:
        chat_detach.heed()
        _elapsed = time.monotonic() - _turn_started
        if _elapsed > api._chat_turn_ceiling_s():
            raise api.ChatTurnCeiling(_elapsed, tool_call_count)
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

        if tool_call_count >= api._TOOL_CALL_CAP:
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
                        ),
                    }
                )
            cap_results.append({'type': 'text', 'text': chat_vendor_rounds.CAP_SUMMARISE_TEXT})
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
                spent.add(final_stream.get_final_message())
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
                    ),
                }
            )
            tool_call_count += 1
        messages_list.append({'role': 'user', 'content': tool_results})

    # Every round of the turn (absent usage degrades to None).
    tokens_input, tokens_output, key_cost = spent.totals(stream_model)
    return ''.join(chunks), tokens_input, tokens_output, key_cost
