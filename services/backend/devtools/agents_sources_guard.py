"""What stops an agent's source calls (R777) without a wall clock: an agent's turn may run for
hours, so it is never told to stop for having worked long. It is stopped for working BADLY:

  - a LOOP: the same call with the same answer. The 3rd time it is told; after the 4th that call
    is refused for the turn. A call whose answer changes (polling) is never a loop;
  - an ERROR STREAK: one tool failing with the same error 3 times in a row is refused for the turn
    (a fix and a retry are allowed before that);
  - a source that LIMITS REQUESTS (it answered HTTP 429, `llm_core`'s `SourceLimited`): its calls
    wait out its Retry-After, else a truncated exponential backoff with jitter. Nothing is ever
    retried for the agent;
  - a token BUCKET per turn, and a BACKSTOP on the turn's calls.

Pure: `admit` and `settle` read and return the turn's state (`AgentTurn.source_guard`), so the
caller stores it under its lock. Every number is here. AI Chat's caps are its own. The state also
keeps each source's tool kinds (`tools_of`), so a refusal needs no dial.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass
from datetime import datetime, timedelta

LOOP_NOTE_AT, LOOP_BLOCK_AFTER = 3, 4
ERROR_STREAK = 3
BACKOFF_FIRST_S, BACKOFF_MOST_S = 1, 32
BUCKET, REFILL_S = 60, 5
BACKSTOP = 2000
REMEMBERED = 50

LOOP_NOTE = ('Same call, same answer three times — try a different approach, or say why you need '
             'to repeat it.')  # fmt: skip
LOOP = (
    'You made this call {n} times and got the same answer each time; it is refused for this turn.'
)
STREAK = '{tool} failed the same way {n} times in a row; it is refused for this turn. Tell the person what failed.'
LIMITED = '{source} is limiting requests; try again in {wait} s.'
BUCKET_EMPTY = 'You made many source calls in a short time; try again in {wait} s.'
BACKSTOP_HIT = (
    f'This turn has made {BACKSTOP} source calls, the most one turn may. Answer with what you have.'
)


@dataclass(frozen=True)
class Call:
    source: str
    tool: str
    args: dict

    @property
    def key(self) -> str:
        """The call, whitespace and key order aside."""
        return _digest([self.source, self.tool, _canon(self.args)])

    @property
    def tool_key(self) -> str:
        return _digest([self.source, self.tool])


@dataclass(frozen=True)
class Answer:
    text: str
    failed: bool = False
    limited: bool = False
    retry_after: int | None = None


def _canon(value):
    if isinstance(value, dict):
        return {k: _canon(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return [_canon(v) for v in value]
    return ' '.join(value.split()) if isinstance(value, str) else value


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def _last(items: dict) -> dict:
    return dict(list(items.items())[-REMEMBERED:])


def _seconds(until: str, now: datetime) -> int:
    return max(1, round((datetime.fromisoformat(until) - now).total_seconds()))


def _refill(state, now: datetime) -> float:
    bucket = state.get('bucket') or {'tokens': BUCKET, 'at': now.isoformat()}
    gained = (now - datetime.fromisoformat(bucket['at'])).total_seconds() / REFILL_S
    return min(BUCKET, bucket['tokens'] + gained)


def admit(state: dict, call: Call, now: datetime) -> tuple[dict, str]:
    """`(state, '')` with the call counted and taken from the bucket, or `(state, why not)`."""
    if state.get('calls', 0) >= BACKSTOP:
        return state, BACKSTOP_HIT
    if call.key in state.get('looped', []):
        return state, LOOP.format(n=LOOP_BLOCK_AFTER)
    if (state.get('streaks') or {}).get(call.tool_key, [None, 0])[1] >= ERROR_STREAK:
        return state, STREAK.format(tool=call.tool, n=ERROR_STREAK)
    held = (state.get('backoff') or {}).get(call.source)
    if held and datetime.fromisoformat(held['until']) > now:
        return state, LIMITED.format(source=call.source, wait=_seconds(held['until'], now))
    tokens = _refill(state, now)
    if tokens < 1:
        return state, BUCKET_EMPTY.format(wait=max(1, round((1 - tokens) * REFILL_S)))
    bucket = {'tokens': tokens - 1, 'at': now.isoformat()}
    return {**state, 'calls': state.get('calls', 0) + 1, 'bucket': bucket}, ''


def settle(state: dict, call: Call, answer: Answer, now: datetime) -> tuple[dict, str, str]:
    """`(state, note to add to the answer, refusal instead of it)` once the call has answered."""
    if answer.limited:
        return _limited(state, call, answer.retry_after, now)
    state = {
        **state,
        'backoff': {k: v for k, v in (state.get('backoff') or {}).items() if k != call.source},
    }
    state = _streak(state, call, answer.text if answer.failed else None)
    return _loop(state, call, answer.text)


def tools_of(state: dict, source: str, write: bool) -> dict | None:
    """`{tool: [wire name, 'read' | 'change' | 'held']}` the source listed this turn at this
    access, or None: a kind depends on the access, so a changed access lists again."""
    kept = (state.get('tools') or {}).get(source) or {}
    return kept.get('tools') if kept.get('write') == write else None


def with_tools(state: dict, source: str, write: bool, tools: dict) -> dict:
    return {
        **state,
        'tools': {**(state.get('tools') or {}), source: {'write': write, 'tools': tools}},
    }


def _limited(state, call, said, now):
    backoff = dict(state.get('backoff') or {})
    step = (backoff.get(call.source) or {}).get('step', 0)
    if said is None:
        most = min(BACKOFF_MOST_S, BACKOFF_FIRST_S * 2**step)
        said = max(BACKOFF_FIRST_S, round(random.uniform(most / 2, most)))
    backoff[call.source] = {'until': (now + timedelta(seconds=said)).isoformat(), 'step': step + 1}
    return {**state, 'backoff': backoff}, '', LIMITED.format(source=call.source, wait=said)


def _streak(state, call, error):
    streaks = dict(state.get('streaks') or {})
    last = streaks.pop(call.tool_key, [None, 0])
    if error is not None:
        said = _digest(error)
        streaks[call.tool_key] = [said, last[1] + 1 if last[0] == said else 1]
    return {**state, 'streaks': _last(streaks)}


def _loop(state, call, text):
    seen = dict(state.get('seen') or {})
    said = _digest(text)
    last = seen.pop(call.key, [None, 0])
    n = last[1] + 1 if last[0] == said else 1
    seen[call.key] = [said, n]
    state = {**state, 'seen': _last(seen)}
    if n >= LOOP_BLOCK_AFTER:
        state['looped'] = [*state.get('looped', []), call.key][-REMEMBERED:]
    return state, LOOP_NOTE if n >= LOOP_NOTE_AT else '', ''
