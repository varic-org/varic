from __future__ import annotations

LIMIT = 3800  # a Slack message under 4000 characters shows whole; this leaves a margin
FENCE = '```'
KEEP, TOPIC = 50, 120


def parts(text) -> list[str]:
    from agentbuilder.slack import to_mrkdwn

    out, cur, fenced = [], '', False
    cut, lines = LIMIT - 20, []
    for line in to_mrkdwn(text, mentions=True).split('\n'):
        while len(line) > cut:
            at = _safe_cut(line, cut)
            lines.append(line[:at])
            line = line[at:]
        lines.append(line)
    for line in lines:
        if cur and len(cur) + len(line) + 1 > LIMIT - 10:
            out.append(cur + f'\n{FENCE}' * fenced)
            cur = f'{FENCE}\n' * fenced
        cur += ('\n' if cur and not cur.endswith('\n') else '') + line
        fenced ^= line.count(FENCE) % 2 == 1
    return [*out, cur]


def _safe_cut(line, cut) -> int:
    """Where to cut a line too long for one message: after a space near the end, else before a
    <link>/<@mention> or &entity; the cut would split (Slack would show it broken)."""
    at = line.rfind(' ', cut // 2, cut) + 1 or cut
    opened = line.rfind('<', 0, at)
    if opened > line.rfind('>', 0, at) and opened > 0:
        at = opened
    amp = line.rfind('&', max(0, at - 8), at)
    if amp > 0 and ';' not in line[amp:at]:
        at = amp
    return at


def unheard(msgs, request_ts, since, bot) -> list:
    msgs = [m for m in msgs if m.get('ts') != request_ts]
    if since is not None:
        return [m for m in msgs if float(m.get('ts') or 0) > since and m.get('user') != bot]
    return msgs if len(msgs) <= KEEP else msgs[:1] + msgs[1 - KEEP :]


def where(name, topic, dm) -> str:
    if dm:
        return 'In a direct message'
    topic = ' '.join(topic.replace('(', ' ').replace(')', ' ').split())[:TOPIC].strip()
    return f'In #{name}' + (f' (topic: {topic})' if topic else '')


def code(text, most=300) -> str:
    """A command as Slack shows it literally: inline when it is one line, else a block. Escaped,
    so nothing in it becomes a link or a mention."""
    text = str(text or '').strip()
    text = f'{text[:most]}…' if len(text) > most else text
    text = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    if '\n' in text or '`' in text:
        return '\n```\n' + text.replace('```', "'''") + '\n```\n'
    return f'`{text}`'
