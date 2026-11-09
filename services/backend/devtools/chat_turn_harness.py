"""Send one chat turn through the streamed route — the only chat route there is — and read
it back the way the retired buffered `/chat/` answered: a 4xx response is returned as it is,
a 200 is drained and its `.json()` is the done frame (`conversation_id`, `message_id`, …) plus
`reply`, the text the turn streamed. A test harness, not a test (no `test` prefix)."""

import json


class Turn:
    """A drained 200: `content` is the SSE bytes, `json()` the done frame plus `reply`."""

    status_code = 200

    def __init__(self, content):
        self.content = content
        self.frames = [
            json.loads(line[len('data: ') :])
            for line in content.decode().splitlines()
            if line.startswith('data: ')
        ]
        self.done = next((f for f in self.frames if f.get('done')), {})
        self.reply = ''.join(f['delta'] for f in self.frames if isinstance(f.get('delta'), str))

    def __getitem__(self, header):
        return {'Content-Type': 'text/event-stream'}[header]

    def json(self):
        return {**self.done, 'reply': self.done.get('reply', self.reply)}


def send(client, project, body):
    resp = client.post(
        f'/api/devtools/chat/stream/?project_id={project.id}',
        data=json.dumps(body),
        content_type='application/json',
    )
    return Turn(b''.join(resp.streaming_content)) if resp.status_code == 200 else resp
