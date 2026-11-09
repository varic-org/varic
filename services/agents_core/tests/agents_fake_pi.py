"""Offline Pi RPC fixture, using the recorded-format examples from Pi docs/json.md."""

import json
import os
import sys
import time


def transcript(text='The file says hello.'):
    assistant = {
        'role': 'assistant',
        'content': [{'type': 'text', 'text': text}],
        'stopReason': 'stop',
        'model': 'fake-model-1',
        'timestamp': 1733234401000,
        'usage': {'input': 50, 'cacheRead': 950, 'cacheWrite': 0, 'output': 10},
    }
    return [
        {'type': 'response', 'id': 'turn', 'command': 'prompt', 'success': True},
        {'type': 'agent_start'},
        {'type': 'turn_start'},
        {
            'type': 'message_start',
            'message': {'role': 'assistant', 'content': [], 'stopReason': 'pending'},
        },
        {
            'type': 'message_update',
            'assistantMessageEvent': {
                'type': 'toolcall_start',
                'contentIndex': 0,
                'id': 'call_1',
                'toolName': 'read',
            },
        },
        {
            'type': 'message_update',
            'assistantMessageEvent': {
                'type': 'toolcall_end',
                'contentIndex': 0,
                'toolCall': {
                    'type': 'toolCall',
                    'id': 'call_1',
                    'name': 'read',
                    'arguments': {'path': 'README.md'},
                },
            },
        },
        {
            'type': 'tool_execution_start',
            'toolCallId': 'call_1',
            'toolName': 'read',
            'args': {'path': 'README.md'},
        },
        {
            'type': 'tool_execution_update',
            'toolCallId': 'call_1',
            'toolName': 'read',
            'partialResult': {'content': [{'type': 'text', 'text': 'hel'}]},
        },
        {
            'type': 'tool_execution_end',
            'toolCallId': 'call_1',
            'toolName': 'read',
            'result': {'content': [{'type': 'text', 'text': 'hello'}]},
            'isError': False,
        },
        {
            'type': 'turn_end',
            'message': {'role': 'assistant', 'stopReason': 'toolUse'},
            'toolResults': [],
        },
        {'type': 'turn_start'},
        {
            'type': 'message_start',
            'message': {'role': 'assistant', 'content': [], 'stopReason': 'pending'},
        },
        {
            'type': 'message_update',
            'assistantMessageEvent': {'type': 'text_delta', 'contentIndex': 0, 'delta': text},
        },
        {'type': 'message_end', 'message': assistant},
        {'type': 'turn_end', 'message': assistant, 'toolResults': []},
        {'type': 'agent_end', 'messages': [assistant], 'willRetry': False},
        {'type': 'agent_settled'},
    ]


def emit(event):
    print(json.dumps(event, ensure_ascii=False), flush=True)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    if '--version' in sys.argv:
        print('0.0.0-fake')
        return
    command = json.loads(sys.stdin.buffer.readline())
    prompt = command['message']
    if prompt == 'hang':
        for line in sys.stdin.buffer:
            if json.loads(line)['type'] == 'abort':
                return
    elif prompt == 'exit':
        return
    elif prompt == 'malformed':
        print('not JSON', flush=True)
    elif prompt == 'refuse':
        emit(
            {
                'type': 'response',
                'command': 'prompt',
                'success': False,
                'error': 'Model unavailable.',
            }
        )
    else:
        text = 'The file says hello.'
        if prompt == 'leak':
            text = 'Echo: ' + os.environ['OPENAI_API_KEY']
        if prompt == 'unicode':
            text = 'hello\u2028world\u2029!'
        if prompt == 'retry':
            emit(
                {
                    'type': 'message_end',
                    'message': {
                        'role': 'assistant',
                        'content': [],
                        'stopReason': 'error',
                        'errorMessage': 'Overloaded.',
                    },
                }
            )
            emit({'type': 'agent_end', 'messages': [], 'willRetry': True})
            emit({'type': 'auto_retry_start', 'attempt': 1, 'delayMs': 1})
            time.sleep(0.03)
        stream = transcript(text)
        if prompt == 'fail':
            stream[-4]['message'] = {
                'role': 'assistant',
                'content': [],
                'stopReason': 'error',
                'errorMessage': 'Provider unavailable.',
            }
        for event in stream:
            emit(event)
    # RPC is long-lived, even after agent_settled. Parent must close/kill it.
    sys.stdin.buffer.read()


if __name__ == '__main__':
    main()
