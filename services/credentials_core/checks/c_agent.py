"""Check 12: agents, the way pi really calls this server — on either wire (H1).

Agents run through the `pi` harness on the wire the connection detected: `openai-completions`
on Chat Completions, `anthropic-messages` on the Messages API (`agents_core.login.endpoint`).
pi's request is not Varic's own chat payload (its tools, system prompt, budget field, stream
options), so this check replays pi's captured first request for that wire
(`pi_1_0_2_request.json` / `pi_1_0_2_messages_request.json`) to the address pi dials
(`urlguard.agent_url`, the same function `login.endpoint` uses) with the header pi's SDK
sends there. It must positively pass to save (E3): Unsupported blocks too.
"""

import copy

from .. import serverprobe, urlguard
from .catalog import check
from .result import FAILED, INCONCLUSIVE, NO_ANSWER_IN_TIME, PASSED, REQUIRED, UNSUPPORTED, Result

PROMPT = 'Read the file README.md.'
NO_AGENT_ROUTE = "Agents won't run on this server: the address pi uses answered HTTP {code}."


def _wire(ctx):
    return 'messages' if ctx.wire == serverprobe.WIRE_MESSAGES else 'chat-completions'


def request(ctx):
    body = copy.deepcopy(ctx.kit.pi[_wire(ctx)]['request'])
    body['model'] = ctx.model
    body['messages'][-1] = {'role': 'user', 'content': [{'type': 'text', 'text': PROMPT}]}
    return body


def headers(ctx):
    if not ctx.secret:
        return dict(serverprobe.MESSAGES_VERSION) if _wire(ctx) == 'messages' else {}
    if _wire(ctx) == 'messages':
        return {**serverprobe.MESSAGES_VERSION, 'x-api-key': ctx.secret}
    return {'Authorization': f'Bearer {ctx.secret}'}


def url(ctx):
    base, path = urlguard.agent_url(ctx.base_url, ctx.wire)
    return base + path


@check(
    'agent_path',
    12,
    REQUIRED,
    'Runs agents',
    features='AK',
    explain="Agents run through a coding agent (pi) that streams its tool calls on your server's "
    'API. Varic sent exactly what pi sends, to the address pi uses.',
)
def agent_path(ctx):
    ex = ctx.stream(request(ctx), url=url(ctx), headers=headers(ctx))
    out = lambda status, reason='': Result('agent_path', status, reason, requests=[ex.detail])
    if ex.error == 'timeout':
        return out(INCONCLUSIVE, NO_ANSWER_IN_TIME)
    if ex.status in (404, 405):
        # Unsupported means pi has no route here at all; it blocks like a failure (E3).
        return out(UNSUPPORTED, NO_AGENT_ROUTE.format(code=ex.status))
    problem = ctx.problem(ex)
    if problem:
        return out(*problem)
    reply = ex.reply
    if not ex.content_events:
        return out(FAILED, 'It did not stream its answer, and pi reads a stream.')
    if not reply.calls:
        if ctx.kit.prose_call(reply.text):
            return out(FAILED, 'The model wrote the call as text instead of making one.')
        return out(FAILED, 'It answered without calling pi’s read tool.')
    call = reply.calls[0]
    if call.name != 'read':
        return out(FAILED, f'It called {call.name or "a tool with no name"}, not read.')
    if call.args is None:
        return out(FAILED, 'The streamed tool call’s arguments are not a JSON object.')
    if not (ex.ended or reply.stop):
        return out(FAILED, 'The stream broke off before it finished.')
    return out(PASSED)
