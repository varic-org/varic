import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAYS = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
FIELD = re.compile(r'{{\s*([\w.-]+)\s*}}')
FIELD_PATH = re.compile(r'[\w-]+(\.[\w-]+)*')
MAX_BODY = 1_000_000


MIN_EVERY, MAX_EVERY = 5, 7 * 24 * 60
MAX_PROMPT = 20_000
MAX_CHANNEL = 320  # Teams' "Team › Channel": a team name runs to 256 characters, a channel's to 50
MAX_ORIGIN = 200
TIME = re.compile(r'([01]?\d|2[0-3]):[0-5]\d')
CRON_PART = re.compile(r'(\*|\d+(-\d+)?)(/\d+)?')


def check(kind, config):
    prompt = config.get('prompt', '')
    if not isinstance(prompt, str) or len(prompt) > MAX_PROMPT:
        raise ValueError(f'The prompt is text, at most {MAX_PROMPT} characters.')
    name = config.get('channel_name', '')
    if not isinstance(name, str) or len(name) > MAX_CHANNEL:
        raise ValueError(f'A channel name is text, at most {MAX_CHANNEL} characters.')
    if config.get('approvals', '') not in ('', 'ask', 'auto', 'all'):
        raise ValueError("A trigger's approvals are ask, auto or all.")
    if kind == 'schedule':
        if not prompt.strip():
            raise ValueError('Say what the agent should do each time the schedule runs.')
        if next_fire(config, datetime.now(timezone.utc)) is None:
            raise ValueError('That time has passed.')
    if not isinstance(config.get('continue', False), bool):
        raise ValueError('"Continue the same chat" is on or off.')
    if any(not isinstance(config.get(k, False), bool) for k in ('own_chats', 'quiet')):
        raise ValueError('"own_chats" and "quiet" are on or off.')
    only = config.get('only', {})
    if not isinstance(only, dict) or any(
        not FIELD_PATH.fullmatch(k) or not isinstance(v, list) or not v
        or any(not isinstance(x, str) for x in v) for k, v in only.items()
    ):  # fmt: skip
        raise ValueError(
            '"only" maps a field to the list of values to accept, e.g. {"action": ["opened"]}.'
        )
    if 'github' in config:
        check_github(kind, config['github'])
    words = config.get('words')
    if kind == 'match' and (not isinstance(words, list) or any(not isinstance(w, str) for w in words)
                            or not any(w.strip() for w in words)):  # fmt: skip
        raise ValueError('Add at least one word to match.')


def check_routes(config):
    routes = config.get('routes') if isinstance(config, dict) else None
    if not isinstance(routes, list) or not routes or any(
        not isinstance(r, dict) or not str(r.get('name') or '').strip()
        or type(r.get('agent_id')) is not int for r in routes
    ):  # fmt: skip
        raise ValueError('Add at least one route, each with a name and an agent.')
    if not isinstance(config.get('model') or '', str):
        raise ValueError('The model must be text.')


def _zone(name, fallback):
    if name in (None, ''):
        return fallback
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError, OSError):  # 'US' is a folder
        raise ValueError(f'Unknown time zone: {name}.') from None


def next_fire(config, after):
    """The first scheduled moment strictly after `after`, as an aware datetime. A schedule is
    one of: `at` (once; None once it has passed), `every` (whole minutes, repeating), `cron`
    (five fields), or `days` + `time`."""
    local = after.astimezone(_zone(config.get('tz'), after.tzinfo))
    if 'at' in config:
        at = _moment(config['at'])
        return at if at > after else None
    if 'every' in config:
        every = config['every']
        if type(every) is not int or not MIN_EVERY <= every <= MAX_EVERY:
            raise ValueError(f'Repeat every {MIN_EVERY} minutes to 7 days, in whole minutes.')
        step = after.astimezone(timezone.utc).replace(second=0, microsecond=0) + timedelta(
            minutes=every
        )
        return step.astimezone(local.tzinfo)
    if 'cron' in config:
        if not isinstance(config['cron'], str):
            raise ValueError('A cron schedule has five fields: minute hour day month weekday.')
        return _cron_next(config['cron'], local)
    days, time = config.get('days') or list(DAYS), config.get('time', '09:00')
    if not isinstance(days, list) or any(d not in DAYS for d in days):
        raise ValueError('Days must be mon..sun.')
    if not isinstance(time, str) or not TIME.fullmatch(time):
        raise ValueError('The time is HH:MM.')
    hh, mm = (int(x) for x in time.split(':'))
    for offset in range(8):
        day = local + timedelta(days=offset)
        at = day.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if DAYS[at.weekday()] in days and _later(at, after):
            return at
    raise ValueError('That schedule never fires.')


def _later(at, after):
    """Whether wall-clock `at` comes after `after` on the real clock: Python compares two times of
    one zone by their wall clock, so a time in an hour that happens twice would pass as later."""
    return at.astimezone(timezone.utc) > after.astimezone(timezone.utc)


def _moment(text):
    try:
        at = datetime.fromisoformat(str(text))
    except ValueError:
        raise ValueError('A one-time run is an ISO time, e.g. 2026-10-08T17:30:00+05:30.') from None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _field(text, lo, hi):
    out = set()
    for part in text.split(','):
        if not CRON_PART.fullmatch(part):
            raise ValueError(f'"{part}" is not a cron field.')
        base, _, step = part.partition('/')
        if base == '*':
            start, end = lo, hi
        elif '-' in base:
            start, end = (int(x) for x in base.split('-'))
        else:
            start = end = int(base)
        if not (lo <= start <= end <= hi):
            raise ValueError(f'"{part}" is outside {lo}-{hi}.')
        if step and not int(step):
            raise ValueError(f'"{part}" repeats every 0.')
        out.update(range(start, end + 1, int(step) if step else 1))
    return out


def once_an_hour(cron):
    return len(_field(cron.split()[0], 0, 59)) == 1


def _cron_next(expr, after):
    """The next minute a five-field cron (minute hour day month weekday, 0 or 7 = Sunday)
    matches, strictly after `after`. Day and weekday combine as cron does: either, when both set."""
    fields = expr.split()
    if len(fields) != 5:
        raise ValueError('A cron schedule has five fields: minute hour day month weekday.')
    try:
        minute, hour, mday, month, wday = (_field(f, lo, hi) for f, (lo, hi) in
                                           zip(fields, [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)], strict=True))  # fmt: skip
    except ValueError as exc:
        raise ValueError(f'That cron schedule is not valid: {exc}') from None
    wday = {d % 7 for d in wday}
    any_day, any_wday = fields[2] == '*', fields[4] == '*'
    first = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    day = first.replace(hour=0, minute=0)
    for _ in range(4 * 366):
        cron_wday = (day.weekday() + 1) % 7  # cron: 0 = Sunday
        day_ok = (
            (day.day in mday and cron_wday in wday)
            if any_day or any_wday
            else (day.day in mday or cron_wday in wday)
        )
        if day.month in month and day_ok:
            for h in sorted(hour):
                for m in sorted(minute):
                    if _later(at := day.replace(hour=h, minute=m), after):
                        return at
        day += timedelta(days=1)
    raise ValueError('That cron schedule never fires.')


def describe(kind, config):
    if kind == 'schedule' and config.get('at'):
        return f'Once at {_moment(config["at"]).strftime("%Y-%m-%d %H:%M %Z")}'
    if kind == 'schedule' and config.get('every'):
        m = int(config['every'])
        return f'Every {m // 60} h' if m % 60 == 0 else f'Every {m} min'
    if kind == 'schedule' and config.get('cron'):
        return f'Cron {config["cron"]}'
    if kind == 'schedule':
        days = config.get('days') or list(DAYS)
        when = ', '.join(d.title() for d in days)
        if set(days) == set(DAYS[:5]):
            when = 'Weekdays'
        if len(days) == 7:
            when = 'Every day'
        return f'{when} at {config.get("time", "09:00")}'
    return kind


def new_token():
    """A webhook URL's token, and the hash that is all anyone keeps of it."""
    token = secrets.token_urlsafe(24)
    return token, hashlib.sha256(token.encode()).hexdigest()


def token_ok(expected_hash, token):
    got = hashlib.sha256(token.encode()).hexdigest()
    return bool(expected_hash) and hmac.compare_digest(expected_hash, got)


def accepts(only, payload):
    """Whether the JSON body passes a webhook's `only` filter: each named field holds one of its values."""
    for path, allowed in (only or {}).items():
        value = payload
        for key in path.split('.'):
            value = value.get(key) if isinstance(value, dict) else None
        if value not in allowed:
            return False
    return True


def render(template, payload):
    """`{{issue.title}}` from the JSON body, `{{body}}` for all of it; unknown fields are empty."""
    whole = (
        json.dumps(payload, indent=2)[:20000] if not isinstance(payload, str) else payload[:20000]
    )
    if not (template or '').strip():
        return f'A webhook arrived. Its body:\n\n```json\n{whole}\n```'

    def field(m):
        if m.group(1) == 'body':
            return whole
        value = payload
        for key in m.group(1).split('.'):
            value = value.get(key) if isinstance(value, dict) else None
        return '' if value is None else value if isinstance(value, str) else json.dumps(value)

    return FIELD.sub(field, template)


def fields(template):
    """The `{{field}}` names a prompt template takes, in order; `{{body}}` is not one."""
    return list(dict.fromkeys(f for f in FIELD.findall(template or '') if f != 'body'))


def filled(inputs):
    """The JSON body that holds `inputs`: {'issue.title': 'x'} -> {'issue': {'title': 'x'}}."""
    body = {}
    for path, value in inputs.items():
        node, *rest = body, *path.split('.')
        for key in rest[:-1]:
            node = node.setdefault(key, {})
            if not isinstance(node, dict):
                raise ValueError(f'"{path}" is inside another field.')
        if isinstance(node.get(rest[-1]), dict):
            raise ValueError(f'"{path}" holds other fields.')
        node[rest[-1]] = value
    return body


#: A GitHub webhook trigger's events: GitHub's event name, what the payload must hold (a field
#: by its dotted path), how a run reads in its list, and the prompt when the trigger names none.
#: A label added runs for the trigger's own label; a review asked for runs when the reviewer
#: asked is the account the workspace acts as (`ASKED`, read by the server).
GITHUB = {
    'pull_request': ('pull_request', {'action': 'opened'}, 'PR #{{number}}',
                     'GitHub: pull request #{{number}} "{{pull_request.title}}" was opened in '
                     '{{repository.full_name}}: {{pull_request.html_url}}'),
    'labeled': ('pull_request', {'action': 'labeled'}, 'PR #{{number}} labeled',
                'GitHub: the label "{{label.name}}" was added to pull request #{{number}} '
                '"{{pull_request.title}}" in {{repository.full_name}}: '
                '{{pull_request.html_url}}. A person asks for it now, even when it was done '
                'for this commit before.'),
    'review_requested': ('pull_request', {'action': 'review_requested'}, 'PR #{{number}} review asked',
                         'GitHub: your review was asked for on pull request #{{number}} '
                         '"{{pull_request.title}}" in {{repository.full_name}}: '
                         '{{pull_request.html_url}}. A person asks for it now, even when it was '
                         'done for this commit before.'),
    'issues': ('issues', {'action': 'opened'}, 'issue #{{issue.number}}',
               'GitHub: issue #{{issue.number}} "{{issue.title}}" was opened in '
               '{{repository.full_name}}: {{issue.html_url}}'),
    'push': ('push', {'ref': 'refs/heads/main'}, 'push to main',
             'GitHub: {{pusher.name}} pushed to main in {{repository.full_name}}: {{compare}}'),
}  # fmt: skip
ASKED = 'review_requested'
REPO = re.compile(r'[\w-][\w.-]*/(?!\.{1,2}$)[\w.-]+')
LABEL_MAX = 50


def check_github(kind, github):
    """`config.github` = {event, repo}, and `label` for a label added: a webhook that runs only
    for that event in that repo."""
    if kind != 'webhook':
        raise ValueError('Only a webhook listens to GitHub.')
    if not isinstance(github, dict) or github.get('event') not in GITHUB:
        raise ValueError(f'Pick a GitHub event: one of {", ".join(GITHUB)}.')
    labeled = github['event'] == 'labeled'
    if set(github) != {'event', 'repo'} | ({'label'} if labeled else set()):
        raise ValueError(
            'Name the label to listen for.' if labeled else 'Give an event and a repo.'
        )
    if not isinstance(github['repo'], str) or not REPO.fullmatch(github['repo']):
        raise ValueError('Pick a repository, as owner/name.')
    label = github.get('label')
    if labeled and not (isinstance(label, str) and 0 < len(label.strip()) <= LABEL_MAX):
        raise ValueError(f'Name the label to listen for, up to {LABEL_MAX} characters.')


def github_accepts(github, event, payload):
    """Whether a GitHub delivery (`event` is its X-GitHub-Event header) is the trigger's event in
    its repo, with its label when it names one. A ping, and any other event or repo, is not."""
    name, needs, _, _ = GITHUB[github['event']]
    body = payload if isinstance(payload, dict) else {}
    repo = (body.get('repository') or {}).get('full_name')
    label = str((body.get('label') or {}).get('name') or '').strip().lower()
    return (event == name and str(repo or '').lower() == github['repo'].lower()
            and accepts({k: (v,) for k, v in needs.items()}, payload)
            and ('label' not in github or label == github['label'].strip().lower()))  # fmt: skip


def github_run(github, payload):
    """(origin, default prompt) of a GitHub delivery's run."""
    _, _, said, prompt = GITHUB[github['event']]
    return f'GitHub {render(said, payload)}', prompt


def template(config):
    """A webhook's prompt template: its own, else its GitHub event's."""
    own = config.get('prompt') or ''
    if not own.strip() and config.get('github'):
        return GITHUB[config['github']['event']][3]
    return own


def parse(body):
    try:
        return json.loads(body) if body.strip() else {}
    except ValueError:
        return body
