import json
import re

FLOOR = 0.6


def prompt_for(routes, message):
    lines = [f'{i}. {r["name"]}: {r.get("description", "")}' for i, r in enumerate(routes, 1)]
    return (
        'You route messages to the right assistant. Routes:\n' + '\n'.join(lines) +
        f'\n\nMessage:\n{message}\n\nAnswer with JSON only: {{"route": <route number, or 0 if none '
        'fits>, "confidence": <0 to 1>}}'
    )  # fmt: skip


def pick(routes, answer, model):
    """{'route': index or None, 'agent_id', 'confidence', 'model', 'answer'} from a model's answer."""
    found = re.search(r'\{[^{}]*\}', answer or '')
    try:
        got = json.loads(found.group(0)) if found else {}
        index, confidence = int(got.get('route') or 0), float(got.get('confidence') or 0)
    except (TypeError, ValueError):
        index, confidence = 0, 0.0
    ok = 1 <= index <= len(routes) and confidence >= FLOOR
    return {'route': index - 1 if ok else None, 'agent_id': routes[index - 1]['agent_id'] if ok else None,
            'confidence': confidence, 'model': model, 'answer': (answer or '')[:300]}  # fmt: skip


def ask_text(routes):
    options = '\n'.join(f'• *{r["name"]}* — {r.get("description", "")}' for r in routes)
    return f'Which of these did you mean? Mention me again with a little more detail.\n{options}'


INTERVALS = (0, 1, 4, 24)
READ_ONLY = ['read', 'ls', 'find', 'grep']
NOTHING = 'NOTHING'
PROACTIVE_PROMPT = (
    'Proactive check — nobody asked. Look for one concrete way to help with your job right now: '
    'something broken, stale, due or worth knowing. You may read, but do not change, write or send '
    'anything. If you find something, say what it is, why it matters and what you would do, in a '
    f'few lines. If nothing is worth raising, reply with exactly {NOTHING}.'
)


def check_proactive(hours):
    if type(hours) is not int or hours not in INTERVALS:  # `True` is not 1 hour
        raise ValueError('Proactive checks run every 1, 4 or 24 hours, or not at all.')


def found_nothing(text):
    lines = [x.strip(' .!*`').upper() for x in (text or '').splitlines() if x.strip()]
    return bool(lines) and NOTHING in (lines[0], lines[-1])
