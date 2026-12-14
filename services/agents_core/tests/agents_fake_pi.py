"""Offline Pi RPC fixture, using the recorded-format examples from Pi docs/json.md."""

import json
import os
import sys
import time


def transcript(text='The file says hello.', tool='read', refused=False):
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
                'toolName': tool,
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
                    'name': tool,
                    'arguments': {'path': 'README.md'},
                },
            },
        },
        {
            'type': 'tool_execution_start',
            'toolCallId': 'call_1',
            'toolName': tool,
            'args': {'path': 'README.md'},
        },
        {
            'type': 'tool_execution_update',
            'toolCallId': 'call_1',
            'toolName': tool,
            'partialResult': {'content': [{'type': 'text', 'text': 'hel'}]},
        },
        {
            'type': 'tool_execution_end',
            'toolCallId': 'call_1',
            'toolName': tool,
            'result': {'content': [{'type': 'text', 'text': 'hello'}]},
            'isError': refused,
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


def call_model(times):
    """`priced`: dial the model the way pi does -- models.json's openrouter base, its key from
    the env -- and read each answer whole."""
    import urllib.request
    from pathlib import Path

    home = Path(os.environ['PI_CODING_AGENT_DIR'])
    base = json.loads((home / 'models.json').read_text())['providers']['openrouter']['baseUrl']
    for _ in range(times):
        asked = urllib.request.Request(
            f'{base}/chat/completions', data=b'{"stream": true}', method='POST',
            headers={'Authorization': f'Bearer {os.environ["OPENROUTER_API_KEY"]}',
                     'Content-Type': 'application/json'},
        )  # fmt: skip
        with urllib.request.urlopen(asked, timeout=10) as answer:
            answer.read()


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
        tool = 'read'
        if prompt == 'mute':  # a small model that ends on its thinking, with no answer
            text = ''
        if prompt == 'posted':  # it said its piece in Slack and means to add nothing
            text, tool = '', 'slack_post'
        refused = prompt == 'refused'  # its post was refused, and it ended on its thinking
        if refused:
            text, tool = '', 'slack_post'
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
        if prompt == 'priced':
            call_model(2)
        stream = transcript(text, tool, refused)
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
    for line in sys.stdin.buffer:
        asked = json.loads(line)
        if asked.get('type') == 'prompt':
            for event in transcript('Answered when asked again.'):
                emit(event)


if __name__ == '__main__':
    main()
