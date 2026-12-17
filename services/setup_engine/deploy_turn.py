"""How production runs this, the branch setup runs on, and the stop report a person can act on.

Kept out of `conversation.py` (the 500-line wall). Three jobs, all Varic's and none the model's:

- `open_`: read the deploy evidence (`setup_core.runtimes_deploy`) before the runtime pre-step,
  so the versions it installs already follow production (`runtimes_deploy_policy`).
- `facts`: what the first prompt says about production and the branch; `announce` puts a stale
  branch in the thread as the run's first line (R744).
- `report`: the stop report (R745). When a run stops -- the agent's `blocked_by`, a runtime
  stop, Varic's limit -- the outcome carries what failed (the command and its key error line),
  the cause in one sentence, how production does it, what is different here (architecture, OS,
  a system package, the branch) and ONE question with options. The production and "different
  here" halves are Varic's, from the files; only `failed`, `cause` and the question are the
  agent's, and Varic supplies the question when it gives none.
"""

from __future__ import annotations

import re

from setup_core import branch_facts, compose_app, login_recipe, runtimes_deploy
from setup_core import runtimes_deploy_policy as policy
from setup_engine import image_turn

#: The question a stop asks when the agent asked none.
ASK = 'How do you run this locally?'
_MAX = {'failed': 400, 'cause': 400, 'question': 300, 'option': 120}


def open_(conv) -> None:
    conv.deploy = runtimes_deploy.gather(conv._ws.path)
    conv.here = policy.here('native' if conv._machine_spec is None else 'cage')
    #: The compose services that run this repository's own code: how the agent runs it too.
    conv.compose_apps = compose_app.detect(conv._ws.path)
    #: Where the workspace's files are read for the test login's account command.
    conv.read_root = conv._ws.path


def _of(conv) -> tuple:
    """`(deploy, here, branch)`; a conversation that never opened has read none of them."""
    return getattr(conv, 'deploy', None), getattr(conv, 'here', {}), getattr(conv, 'branch', {})


def facts(conv) -> tuple:
    """`(deploy, branch)` blocks for the first prompt; either may be ''."""
    ev, machine, branch = _of(conv)
    deploy = policy.facts_block(ev, machine) if ev is not None else ''
    found = getattr(conv, 'compose_apps', [])
    spec = getattr(conv, '_machine_spec', None)
    # A VM runs the compose file itself, so its facts are the laptop's, not the cage's.
    contained = spec is not None and getattr(spec, 'plane', '') != 'vm'
    apps = compose_app.facts_block(found, contained=contained)
    where = found[0].service if found and not contained else ''
    root = getattr(conv, 'read_root', '')
    login = login_recipe.facts_block(root, where=where) if root else ''
    image = image_turn.facts(conv)
    deploy = '\n\n'.join(b for b in (deploy, image, apps, login) if b)
    return deploy, branch_facts.facts_block(branch)


def announce(conv) -> None:
    said = branch_facts.line(_of(conv)[2])
    if said:
        conv._emit({'event': 'said', 'text': said})


def differs(conv) -> list:
    ev, machine, b = _of(conv)
    out = list(policy.differences(ev, machine)) if ev is not None else []
    branch = branch_facts.difference(b)
    return [branch, *out] if branch else out


def options(conv) -> list:
    out = []
    ev, _, b = _of(conv)
    if branch_facts.stale(b):
        out.append(f'Set up `{branch_facts._name(b["default"])}` instead: it is the default branch')
    if ev is not None and ev.compose:
        out.append('`docker compose up`')
    out += ['By hand: tell me the steps', "It needs a value I don't have: which?"]
    return out


def _clip(value, n: int) -> str:
    s = ' '.join(str(value or '').split())
    return s[:n] + ('...' if len(s) > n else '')


def _you_do(question: str, opts: list) -> str:
    listed = ' '.join(f'({chr(97 + i)}) {o}' for i, o in enumerate(opts))
    return f'{question} {listed}'.strip()


def report(conv, *, failed: str = '', cause: str = '', question: str = '', opts=()) -> dict:
    """A stop report the frontend already draws (`SetupStopReport`), `kind: 'blocked'`."""
    opts = [_clip(o, _MAX['option']) for o in opts or () if str(o or '').strip()][:4]
    question = _clip(question, _MAX['question'])
    if not question or not opts:
        question, opts = question or ASK, opts or options(conv)
    return {
        'kind': 'blocked',
        'why': _clip(cause, _MAX['cause']),
        'failed': _clip(failed, _MAX['failed']),
        'cause': _clip(cause, _MAX['cause']),
        'production': policy.production(_of(conv)[0]) if _of(conv)[0] is not None else '',
        'differs': differs(conv),
        'question': question,
        'options': opts,
        'tried': [],
        'you_do': _you_do(question, opts),
    }


def from_result(conv, res: dict, blocked: str) -> dict:
    """The agent's `blocked_by` result as a stop report: its `failed`/`cause`/`question`/
    `options` when it wrote them (the prompt asks it to), the sentence itself otherwise."""
    opts = res.get('options') if isinstance(res.get('options'), list) else ()
    return report(
        conv,
        failed=str(res.get('failed') or ''),
        cause=str(res.get('cause') or blocked),
        question=str(res.get('question') or ''),
        opts=opts,
    )


def enrich(conv, limit: dict) -> dict:
    """Varic's own limit report (`budget.report`), with production, what is different, and the
    question -- its `why`/`failed`/`tried` are left exactly as Varic wrote them."""
    got = report(conv, failed=limit.get('failed', ''), cause=limit.get('why', ''))
    keep = re.match(r'(Read what failed|Send a message)', limit.get('you_do') or '')
    return {
        **limit,
        'kind': 'limit',
        'production': got['production'],
        'differs': got['differs'],
        'question': got['question'],
        'options': got['options'],
        'you_do': got['you_do'] if keep else limit.get('you_do', ''),
    }


def partial_tail(conv) -> str:
    """A partial result's "what is different here", as a sentence after `why_partial`."""
    said = differs(conv)
    return f' Different from production here: {"; ".join(said)}.' if said else ''


def limited(out: dict | None) -> bool:
    """A stop at Varic's own limit (`budget`), as opposed to one the agent or a runtime named:
    only a limit stop ends the message's corrections and withdraws its questions."""
    got = (out or {}).get('stop_report')
    return bool(got) and got.get('kind', 'limit') == 'limit'
