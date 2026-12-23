"""A trigger the model proposed and Create via AI could not use, in words a person reads: never a
kind, an event or a cron as the code spells it."""

from __future__ import annotations

import re

from agents_core import triggers as shared

GITHUB = {
    'pull_request': 'a pull request opened',
    'labeled': 'a label added to a pull request',
    'review_requested': 'its own review asked for on a pull request',
    'issues': 'an issue opened',
    'push': 'a push to main',
}
KINDS = {
    'schedule': 'a schedule',
    'webhook': 'a webhook',
    'mention': 'a Slack mention',
    'match': 'words in a Slack message',
    'router': 'a Slack router',
    'watch': 'a watched Slack channel',
    **GITHUB,
}
BAD_GITHUB = (
    'Pick a pull request, a review, an issue or a push to main, and its repo as owner/name.'
)
BAD_TIMES = 'Its times could not be read.'
#: Cron weekdays: 0 and 7 are Sunday.
WEEK = ('sun', *shared.DAYS)
AT = re.compile(r'(\d{1,2}) (\d{1,2}) \* \* (\*|[0-7](?:[-,][0-7])*)')
HOURLY = re.compile(r'[0-5]?\d \* \* \* \*')
#: A step that does not divide the hour or the day starts over there: "every" would be wrong.
REPEATS = (
    (re.compile(r'\*/([1-9]\d?) \* \* \* \*'), 60, 'every {} minutes'),
    (re.compile(r'[0-5]?\d \*/([1-9]\d?) \* \* \*'), 24, 'every {} hours'),
)


def _days(field: str) -> list[str]:
    if field == '*':
        return list(shared.DAYS)
    found = set()
    for part in field.split(','):
        lo, _, hi = part.partition('-')
        found |= {WEEK[d] for d in range(int(lo), int(hi or lo) + 1)}
    return [d for d in shared.DAYS if d in found]


def _cron(text: str) -> str:
    """When a cron runs, or '' for one with no short way to say it."""
    expr = ' '.join(text.split())
    if at := AT.fullmatch(expr):
        config = {'time': f'{int(at[2]):02}:{int(at[1]):02}', 'days': _days(at[3])}
        return _schedule(config) if config['days'] else ''
    for pattern, whole, said in REPEATS:
        if (found := pattern.fullmatch(expr)) and whole % int(found[1]) == 0:
            return said.format(found[1])
    return 'every hour' if HOURLY.fullmatch(expr) else ''


def _schedule(config: dict) -> str:
    if isinstance(config.get('cron'), str):
        return _cron(config['cron'])
    if not {'at', 'every', 'days', 'time'} & config.keys():
        return ''
    try:
        shared.check('schedule', {**config, 'prompt': '-'})
    except (ValueError, TypeError):
        return ''
    said = shared.describe('schedule', config)
    return said[0].lower() + said[1:]


def unusable(t) -> str:
    """The sentence for a trigger of a kind no draft may set."""
    said = ''
    if isinstance(t, dict):
        config = t['config'] if isinstance(t.get('config'), dict) else t
        kind = t.get('kind')
        said = _schedule(config) or (KINDS.get(kind, '') if isinstance(kind, str) else '')
    return f"Skipped a trigger the agent can't use{f': {said}' if said else ''}."


def refused(kind: str, config: dict, why: Exception) -> str:
    """The sentence for a trigger a save would refuse."""
    said = str(why) if isinstance(why, ValueError) else 'Its settings could not be read.'
    if kind == 'webhook' and 'github' in config:
        said = BAD_GITHUB
    elif kind == 'schedule' and 'cron' in config and str(config.get('prompt') or '').strip():
        said = BAD_TIMES
    return f'Skipped {KINDS[kind]}: {said}'
