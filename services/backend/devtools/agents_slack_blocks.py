"""The readable text of a message another app posted in Slack. Alert apps leave `text` empty or
vague and say it in `blocks` and `attachments`: this reads all three, says the same thing once,
and keeps every link as `label (url)`. The shapes are Slack's and the posting app's, so anything
unknown or malformed is skipped, never raised. Still escaped as Slack sends it
(`agents_slack.plain`), so only a real mention reads as `<@U123>`."""

from __future__ import annotations

import re

MOST = 8000
MANY = 100  # of any one list
CUT = '(The rest of this post was cut.)'
NO_PREVIEW = '[no preview available]'  # Slack's own `fallback` for an attachment of blocks
_LINK = re.compile(r'<((?:https?://|mailto:)[^|>\s]+)(?:\|([^>]*))?>')
_SPECIAL = re.compile(r'<!(date\^)?([^|>]*)(?:\|([^>]*))?>')  # <!here>, <!date^1^{date}|May 1>
_URL = re.compile(r'(?:https?://|mailto:)[^\s<>|)]+')
_ID = re.compile(r'[A-Z0-9]+')


def text_of(message: dict) -> str:
    parts, seen, size = [], [], 0
    for part in _parts(message):
        part = part.strip('\n').rstrip()
        words, urls = _words(part), _urls(part)
        if not words and not urls or _repeats(words, urls, seen):
            continue
        parts.append(part)
        seen.append((words, urls))
        size += len(part)
        if size > MOST:
            break
    text = _mrkdwn(message.get('text')).strip()
    if parts and text:
        rest = f' {" ".join(w for w, _ in seen)} '
        links = {u for _, urls in seen for u in urls}
        text = '\n'.join(line for line in text.split('\n')
                         if f' {_words(line)} ' not in rest or not _urls(line) <= links)  # fmt: skip
    return _cut('\n'.join(filter(None, [text.strip(), *parts])))


# --- what the message holds, part by part -------------------------------------------------


def _parts(message):
    yield from _blocks(message.get('blocks'))
    for a in _dicts(message.get('attachments')):
        said = False
        for part in _attachment(a):
            said = said or bool(part.strip())
            yield part
        fallback = _mrkdwn(a.get('fallback'))
        if not said and fallback != NO_PREVIEW:
            yield fallback


def _attachment(a):
    yield _mrkdwn(a.get('pretext'))
    yield _linked(_mrkdwn(a.get('author_name')), a.get('author_link'))
    yield _linked(_mrkdwn(a.get('title')), a.get('title_link'))
    yield _mrkdwn(a.get('text'))
    for f in _dicts(a.get('fields')):
        yield ': '.join(filter(None, (_mrkdwn(f.get('title')), _mrkdwn(f.get('value')))))
    yield from _blocks(a.get('blocks'))
    yield _row(a.get('actions'))
    yield _mrkdwn(a.get('footer'))


def _blocks(blocks):
    for b in _dicts(blocks):
        if b.get('type') == 'rich_text':
            yield from _rich(b.get('elements'))
        elif 'rows' in b:
            yield '\n'.join(' | '.join(map(_cell, _list(row))) for row in _list(b['rows']))
        elif 'elements' in b:
            yield _row(b['elements'])
        else:
            yield _linked(_object(b.get('title')), b.get('title_url'))
            yield _object(b.get('text'))
            yield _object(b.get('description'))
            for f in _list(b.get('fields')):
                yield _object(f)
            yield _row([b.get('accessory')])
            if not b.get('title'):
                yield _raw(b.get('alt_text'))


def _row(elements) -> str:
    """A context's or a button row's elements on one line. A button counts for its link alone."""
    out = []
    for e in _dicts(elements):
        if e.get('type') == 'image':
            out.append(_raw(e.get('alt_text')))
        elif e.get('type') == 'button' or isinstance(e.get('text'), dict):
            out.append(_linked(_object(e.get('text')), e['url']) if _str(e.get('url')) else '')
        else:
            out.append(_object(e))
    return ' '.join(filter(None, out))


def _cell(cell) -> str:
    if isinstance(cell, dict) and 'elements' in cell:
        return ' '.join(_rich(cell['elements']))
    return _object(cell)


def _rich(elements):
    for e in _dicts(elements):
        kind, inside = e.get('type'), e.get('elements')
        if kind == 'rich_text_list':
            ordered, indent = e.get('style') == 'ordered', e.get('indent')
            pad = '  ' * min(indent, 8) if isinstance(indent, int) else ''
            yield '\n'.join(f'{pad}{f"{n}." if ordered else "-"} {_inline(item.get("elements"))}'
                            for n, item in enumerate(_dicts(inside), 1))  # fmt: skip
        elif kind == 'rich_text_preformatted':
            yield f'```\n{_inline(inside)}\n```'
        elif kind == 'rich_text_quote':
            yield '\n'.join(f'> {line}' for line in _inline(inside).split('\n'))
        else:
            yield _inline(inside if 'elements' in e else [e])


def _inline(elements) -> str:
    return ''.join(map(_leaf, _dicts(elements)))


def _leaf(e) -> str:
    kind = e.get('type')
    if kind == 'link':
        return _linked(_raw(e.get('text')), e.get('url'))
    if kind == 'user':
        uid = _str(e.get('user_id'))
        return f'<@{uid}>' if _ID.fullmatch(uid) else ''
    if kind == 'emoji':
        return f':{_raw(e.get("name"))}:'
    if kind == 'channel':
        return f'#{_raw(e.get("channel_id"))}'
    if kind == 'broadcast':
        return f'@{_raw(e.get("range"))}'
    return _raw(e.get('text')) or _raw(e.get('fallback'))


# --- strings ------------------------------------------------------------------------------


def _str(v) -> str:
    return v[: 2 * MOST] if isinstance(v, str) else ''


def _list(v) -> list:
    return v[:MANY] if isinstance(v, list) else []


def _dicts(v) -> list:
    return [x for x in _list(v) if isinstance(x, dict)]


def _raw(v) -> str:
    """Text that is not Slack markup: a `<@U123>` typed in it mentions nobody."""
    return _str(v).replace('<', '&lt;').replace('>', '&gt;')


def _mrkdwn(v) -> str:
    text = _LINK.sub(lambda m: _linked(m[2] or '', m[1]), _str(v))
    return _SPECIAL.sub(lambda m: m[3] or ('' if m[1] else f'@{m[2]}'), text)


def _object(v) -> str:
    """A text object, or the bare string some blocks take."""
    if not isinstance(v, dict):
        return _mrkdwn(v)
    return (_mrkdwn if v.get('type') == 'mrkdwn' else _raw)(v.get('text'))


def _linked(label: str, url) -> str:
    url, label = _raw(url), label.strip()
    if not url or not label:
        return url or label
    bare = lambda s: s.split('://')[-1].rstrip('/')  # noqa: E731
    return url if bare(label) == bare(url) else f'{label} ({url})'


def _words(text: str) -> str:
    return ' '.join(re.findall(r'\w+', _URL.sub(' ', text).lower()))


def _urls(text: str) -> set:
    return set(_URL.findall(text))


def _repeats(words, urls, seen) -> bool:
    """Whether an earlier part already says this: the same words, or a phrase within it."""
    phrase = words.count(' ') >= 3
    return any(urls <= had_urls and (words == had or phrase and f' {words} ' in f' {had} ')
               for had, had_urls in seen)  # fmt: skip


def _cut(text: str) -> str:
    if len(text) <= MOST:
        return text
    kept = text[:MOST]
    return f'{kept[: max(kept.rfind(" "), kept.rfind(chr(10)), MOST // 2)].rstrip()}\n{CUT}'
