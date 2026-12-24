import json
import re
from datetime import datetime, timezone

from . import triggers as shared

FLOOR = 0.6
MAX_CRON, MAX_TZ = 100, 64


def prompt_for(routes, message):
    lines = [f'{i}. {r["name"]}: {r.get("description", "")}' for i, r in enumerate(routes, 1)]
    return (
        'You route messages to the right assistant. Routes:\n' + '\n'.join(lines) +
        f'\n\nMessage:\n{message}\n\nAnswer with JSON only: {{"route": <route number, or 0 if none '
        'fits>, "confidence": <0 to 1>}}'
    )  # fmt: skip


def with_context(message, context):
    return '\n'.join(context) + f'\n\n{message}' if context else message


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


READ_ONLY = ['read', 'ls', 'find', 'grep']
NOTHING = 'NOTHING'
PROACTIVE_PROMPT = (
    'This is your scheduled run, and it is part of your job. Do what your instructions say, '
    'now. If they give you no task to do, look for one concrete way to help right now: something '
    'broken, stale, due or worth knowing. You may read, but do not change, write or send anything. '
    'If you find something, say what it is, why it matters and what you would do, in a few lines. '
    f'If nothing is worth raising, your whole reply is the one word {NOTHING}, with no other text.'
)


def check_proactive(cron, tz=''):
    if type(cron) is not str or type(tz) is not str or len(cron) > MAX_CRON or len(tz) > MAX_TZ:
        raise ValueError('A scheduled check takes a cron schedule, or nothing for off.')
    shared.next_fire({'cron': cron or '0 * * * *', 'tz': tz}, datetime.now(timezone.utc))
    if cron and not shared.once_an_hour(cron):
        raise ValueError(
            'A scheduled check runs at most once an hour: make the first (minute) field one number, like 0.'
        )


def proactive_due(cron, tz, last, now):
    return shared.next_fire({'cron': cron, 'tz': tz}, last) <= now


def found_nothing(text):
    lines = [x.strip(' .!*`').upper() for x in (text or '').splitlines() if x.strip()]
    return bool(lines) and NOTHING in (lines[0], lines[-1])


_SAID_NOTHING = re.compile(
    r"\b(nothing|no issues?|no problems?)\b[^.]{0,80}?\b(to (raise|report|flag|investigate|do)|worth "
    r"(raising|reporting|flagging)|(was |is )?found|needs? (attention|doing))\b", re.I)  # fmt: skip
_BUT = re.compile(r'\b(but|however|although|except)\b', re.I)


def proactive_quiet(text):
    """A scheduled check's answer that raised nothing: the word NOTHING, or a short reply that
    says so in a sentence ("there's nothing broken … to investigate") with no "but" after it.
    Only for these checks: losing one empty suggestion costs little; a watch or a job keeps the
    exact word (`found_nothing`)."""
    text = (text or '').strip()
    return found_nothing(text) or (len(text) <= 400 and bool(_SAID_NOTHING.search(text))
                                   and not _BUT.search(text))  # fmt: skip
