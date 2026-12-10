"""What the setup agent writes to the person, read by Varic: the chat it says, and a question
it wrote as prose when it should have asked with the tool.

Split from `conversation.py` at the 500-line wall. Pure text in, text out.
"""

from __future__ import annotations

import re

from setup_engine import agent as setup_agent

_BLOCK_START = re.compile(r'```setup-result.*', re.DOTALL)
_INTERNAL = re.compile(r'setup[- ]result|result block', re.IGNORECASE)
_SENTENCE = re.compile(r'(?<=[.!?])\s+')


def words(text: str) -> str:
    """A round's words for the thread. With no result block in it there is no runbook card to
    show a runbook either, so nothing is cut but the block markers: a last message that opens on
    a `# ` heading reached nobody (run 5, 2026-12-10: 4.6k characters, the thread said nothing)."""
    said = narration(text)
    if said or setup_agent._RESULT_RE.search(text or '') or _BLOCK_START.search(text or ''):
        return said
    return (text or '').strip()


def narration(text: str) -> str:
    """What the agent said to the person in one round. The runbook and the result block are
    Varic's to read -- the runbook card shows one, the verdict the other -- so both are cut,
    and so is any sentence that talks about them."""
    text = _BLOCK_START.sub('', setup_agent._RESULT_RE.sub('', text or ''))
    heading = re.search(r'^# ', text, re.MULTILINE)
    text = text[: heading.start()] if heading else text
    lines = []
    for line in text.splitlines():
        kept = [s for s in _SENTENCE.split(line) if not _INTERNAL.search(s)]
        if line.strip() in ('---', '***', '___'):
            continue
        if kept or not line.strip():
            lines.append(' '.join(kept))
    return '\n'.join(lines).strip()


_ITEM = re.compile(r'^(\s*)(?:\d+[.)]|[-*•+])\s+(.+)$')
_MARKUP = re.compile(r'\*\*|__|`')
_RECOMMENDED = re.compile(r'\s*[(\[]\s*recommended\s*[)\]]', re.IGNORECASE)
_RECOMMENDS_N = re.compile(r'recommend\w*\s+(?:option\s+)?#?(\d+)', re.IGNORECASE)
_LABEL_END = re.compile(r'\s+[—–-]\s+|:\s|\.\s|\s\(')
_LABEL_MAX = 60
_BOLD_HEAD = re.compile(r'\s*(\*\*|__)(.+?)\1')


def _plain(text: str) -> str:
    return _MARKUP.sub('', text).strip().strip('*_').strip()


def _label(item: str) -> str:
    """A choice's short name: its bold head when it has one, else its first clause."""
    item = _RECOMMENDED.sub('', item)
    bold = _BOLD_HEAD.match(item)
    label = _plain(bold.group(2)) if bold else _LABEL_END.split(_plain(item), maxsplit=1)[0]
    label = label.strip()
    label = label.rstrip('.:;,')
    return label if len(label) <= _LABEL_MAX else label[: _LABEL_MAX - 1].rstrip() + '…'


def _options(lines: list) -> tuple[list, str]:
    """The top-level list items as short labels, and the one marked recommended."""
    items = [m for m in (_ITEM.match(line) for line in lines) if m]
    indent = min(len(m.group(1)) for m in items)
    top = [m.group(2) for m in items if len(m.group(1)) == indent]
    options = [_label(t) for t in top]
    marked = [o for o, t in zip(options, top, strict=True) if _RECOMMENDED.search(t)]
    return options, marked[0] if marked else ''


def _split(line: str) -> tuple[list, str]:
    """A line's sentences, less a trailing "I recommend ..." -- returned apart as the hint."""
    sentences = _SENTENCE.split(_plain(line))
    hint = []
    while len(sentences) > 1 and 'recommend' in sentences[-1].lower():
        hint.insert(0, sentences.pop())
    return sentences, ' '.join(hint)


def question_in(text: str) -> dict | None:
    """The question a turn ENDED on, written as prose -- `{lead, question, options,
    recommended}` -- or None when it did not end on one. The last question line must be the
    end of the text, or be followed only by the list of its choices; a question asked in
    passing ("Why did it fail? The port was taken.") is not one."""
    lines = (text or '').strip().splitlines()
    asked = [
        i
        for i, line in enumerate(lines)
        if _split(line)[0][-1].endswith('?') and not _ITEM.match(line)
    ]
    if not asked:
        return None
    q = asked[-1]
    after = [line for line in lines[q + 1 :] if line.strip()]
    before = lines[:q]
    listed = after
    if after and not _ITEM.match(after[0]):
        return None
    if not after:
        start = q
        while start > 0 and (not lines[start - 1].strip() or _ITEM.match(lines[start - 1])):
            start -= 1
        block = [line for line in lines[start:q] if line.strip()]
        listed = block if len(block) >= 2 and all(_ITEM.match(b) for b in block) else []
        before = lines[:start] if listed else before
    sentences, hint = _split(lines[q])
    cut = len(sentences)
    while cut > 0 and sentences[cut - 1].endswith('?'):
        cut -= 1
    options, recommended = _options(listed) if listed else ([], '')
    if len(options) < 2:
        options, recommended = [], ''
    lead = '\n'.join([*before, ' '.join(sentences[:cut])]).strip()
    if options and not recommended:
        n = _RECOMMENDS_N.search(f'{lead} {hint}')
        if n and 0 < int(n.group(1)) <= len(options):
            recommended = options[int(n.group(1)) - 1]
    question = ' '.join(sentences[cut:])
    return {
        'lead': lead,
        'question': f'{question} {hint}' if hint and not recommended else question,
        'options': options,
        'recommended': recommended,
    }


#: "finish" ends a clause ("... and finish", "finish now"): stop and report. With an object it
#: is the work itself -- "finish the setup until the app runs" (run 5, 2026-12-10) is not a stop.
_FINISH = re.compile(
    r'\bfinish(?:\s+(?:now|here|there|up|off))?\s*(?:[.!,;]|$)'
    r"|\b(?:wrap (?:it |this )?up|stop (?:checking|probing|testing|trying)|that'?s enough"
    r"|good enough|call it done|you'?re done)\b|\bas the (?:end )?check\b",
    re.IGNORECASE,
)


def wants_finish(text: str) -> bool:
    """The person told setup to stop checking and finish ("use the title check and finish").
    Binding and immediate: the shell is withdrawn and the next reply is the result block."""
    return bool(_FINISH.search(text or ''))
