"""The agents' side of the pass-through (`llm_core.passthrough`): a CLI's model calls, plus the
two paths only agents have -- `<token>/__gate`, the approvals gate a tool call asks, and
`<token>/__tools`, Varic's own tools -- answered by the hooks gate.py and varic_tools.py set."""

import json

from llm_core import passthrough
from llm_core.passthrough import (  # noqa: F401
    DROP,
    HOP,
    TALLIES,
    TOKENS,
    _join,
    port,
    register,
    revoke,
    tally,
    unix_socket,
    url,
)

#: Providers whose CLI states no price for their calls: what each answer says it cost is tallied.
TALLIED = frozenset({'openrouter'})
on_gate = on_tools = read_input = None


def _answer(rest):
    def answer(token, body):
        asked = json.loads(body or b'{}')
        refused = ''
        if read_input and 'input' in asked:
            asked['input'], refused = read_input(asked.get('tool', ''), asked['input'])
        if refused:
            return (
                {'error': refused} if rest == '__tools' else {'decision': 'deny', 'reason': refused}
            )
        if rest == '__tools':
            return on_tools(token, asked) if on_tools else {'error': 'No tools here.'}
        return on_gate(token, asked) if on_gate else {'decision': 'deny', 'reason': 'No gate.'}

    return answer


passthrough.PATHS.update({rest: _answer(rest) for rest in ('__gate', '__tools')})
