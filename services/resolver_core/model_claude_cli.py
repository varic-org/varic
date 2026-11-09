"""A `ModelRunner` over the `claude` CLI — the runner the REAL-MODEL test tier uses.

This is host code that happens to live here because the real-model tier needs SOME real
transport and this one needs no API key and no dependency (the CLI is already how
`services/orchestrator` reaches a model on desktop). Production hosts are expected to bring
their own: the seam is `seams.ModelRunner`, and nothing in the loop knows about this file.

The CLI turn is stateless, so the whole transcript is re-rendered every turn and the model
answers with ONE tool call as a JSON object. That is a weaker protocol than native tool
use — it can produce prose with no call at all — which is exactly why the loop nudges
instead of failing when a turn yields no call.

IT CANNOT CARRY PICTURES, and says so rather than dropping them. A turn's `images` would
have to reach the subprocess as files, and the CLI is deliberately started with
`--allowedTools ''` so it cannot read anything the loop did not hand it — the whole point
being that every fact the agent has came through OUR tools. Rather than quietly discard a
screenshot the brief has already announced, `_render` states the absence. An agent told it
is blind reasons differently from one that believes it looked and saw nothing.
"""

import json
import shutil
import subprocess

from .seams import ModelReply, ToolCall

CLAUDE = 'claude'
DEFAULT_TIMEOUT = 180


def available() -> bool:
    return shutil.which(CLAUDE) is not None


def _render(transcript, tools) -> str:
    from .resolve_prompt import tool_menu

    parts = ['TOOLS:', tool_menu(tools), '']
    for turn in transcript:
        if turn.role == 'user':
            parts.append('USER:\n' + turn.text)
            if turn.images:
                parts.append(
                    f'(NOTE: {len(turn.images)} screenshot(s) are attached to that message '
                    'and THIS transport cannot show them to you. Do not reason as though you '
                    'have seen the page — work from the text evidence, and refuse rather '
                    'than guess if it is not enough.)'
                )
        elif turn.role == 'assistant':
            calls = ' '.join(f'{c.name}({json.dumps(c.args, sort_keys=True)})' for c in turn.calls)
            parts.append('YOU:\n' + (turn.text or '') + (('\n' + calls) if calls else ''))
        else:
            parts.append(f'TOOL RESULT ({turn.tool_name}):\n{turn.tool_result}')
    parts.append(
        'Reply with EXACTLY ONE tool call as a bare JSON object and nothing else:\n'
        '{"tool": "<name>", "args": {...}}'
    )
    return '\n\n'.join(parts)


def parse_call(text: str) -> tuple:
    """First balanced JSON object in `text` that names a tool. Prose around it is fine."""
    depth = 0
    start = -1
    in_string = escaped = False
    for index, char in enumerate(text or ''):
        if in_string:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == '{':
            if depth == 0:
                start = index
            depth += 1
        elif char == '}':
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    blob = json.loads(text[start : index + 1])
                except ValueError:
                    start = -1
                    continue
                name = blob.get('tool') or blob.get('name')
                if isinstance(name, str) and name:
                    args = blob.get('args') or blob.get('arguments') or {}
                    return (name, args if isinstance(args, dict) else {})
                start = -1
    return ()


class ClaudeCliRunner:
    """One `claude -p` subprocess per turn. No tools of its own — ours are the only ones."""

    def __init__(self, *, model: str = '', cwd: str | None = None, timeout: int = DEFAULT_TIMEOUT):
        self.model = model
        self.cwd = cwd
        self.timeout = timeout
        self.turns = 0

    def run_turn(self, *, system, transcript, tools) -> ModelReply:
        prompt = _render(transcript, tools)
        argv = [CLAUDE, '-p', prompt, '--output-format', 'json', '--allowedTools', '']
        argv += ['--append-system-prompt', system]
        if self.model:
            argv += ['--model', self.model]
        self.turns += 1
        proc = subprocess.run(
            argv, cwd=self.cwd, capture_output=True, text=True, timeout=self.timeout
        )
        if proc.returncode != 0:
            raise RuntimeError(f'claude cli exited {proc.returncode}: {proc.stderr.strip()[:400]}')
        try:
            text = json.loads(proc.stdout).get('result', '')
        except ValueError:
            text = proc.stdout
        parsed = parse_call(text)
        if not parsed:
            return ModelReply(text=text)
        return ModelReply(text=text, calls=(ToolCall(name=parsed[0], args=parsed[1]),))
