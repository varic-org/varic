"""A post to a Slack or Teams channel, as rules and approval cards see it: `slack: post alerts`
is allowed when a rule says so, else asked. The channels picked for an agent reach the box as
such rules, and one "always" adds a channel."""

import re

TOOLS = {'slack_post': 'slack', 'teams_post': 'teams'}
KIND = 'post:'  # an approval card's kind: `post:slack:#alerts`
WHY = 'posts in a channel not on its list'
_SLACK_ID = re.compile(r'[CGD][A-Z0-9]{2,}')


def said(app, channel) -> str:
    """One channel, however it is written: no `#`, and for Teams, which ignores it, no case."""
    text = ' '.join(str(channel or '').split()).lstrip('#').strip()
    return text.lower() if app == 'teams' else text


def label(app, channel) -> str:
    """The channel as a person reads it: `#alerts`, `Ops › Alerts`, or the id it was given as."""
    text = ' '.join(str(channel or '').split()).lstrip('#').strip()
    return f'#{text}' if app == 'slack' and text and not _SLACK_ID.fullmatch(text) else text


def subject(app, channel) -> str:
    """What a rule matches. With no channel it is the run's own thread, which never asks."""
    return f'{app}: post {said(app, channel)}'.rstrip()


def shown(varic, args) -> tuple[str, str]:
    """(what the card shows: the channel, then the whole message; what rules match)."""
    app, channel = TOOLS[varic], args.get('channel')
    head = f'{app}: post {label(app, channel)}'.rstrip()
    return f'{head}\n{args.get("text") or ""}', subject(app, channel)


def kinds(varic, args) -> list:
    """The card's kind, for "always": this channel, whatever the message."""
    app = TOOLS.get(varic)
    channel = label(app, args.get('channel')) if app and isinstance(args, dict) else ''
    return [f'{KIND}{app}:{channel}'] if channel else []


def of_kind(kind) -> tuple[str, str] | None:
    """(app, channel) of a card's kind, None when it is not a post."""
    if not isinstance(kind, str) or not kind.startswith(KIND):
        return None
    app, _, channel = kind[len(KIND) :].partition(':')
    return (app, channel) if app in TOOLS.values() and channel else None
