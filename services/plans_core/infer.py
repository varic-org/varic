"""A plan that left its ```varic-plan block off, recognised and given one.

Beside the fence parser rather than in it: parse_plan_fence never guesses, and this does,
on purpose and only for a plan-mode reply that carries the plan's own sections.
"""

import json
import re

from . import PLAN_TAG, scan_fences

#: The sections PLAN_MODE_INSTRUCTIONS asks for that every plan has (Assumptions and Open
#: questions may be omitted or empty).
_PLAN_SECTIONS = ('current state', 'goal', 'approach')
_HEADING = re.compile(r'^ {0,3}(#{1,6})[ \t]+(.+?)[ \t#]*$')


def infer_plan_meta(text: str) -> dict | None:
    """The fence's metadata for a plan that left its ```varic-plan block off.

    Open-weight models write the whole plan and then skip the block (Qwen3.6, 2026-10-21:
    two plans in a row became prose, no document). A reply that has the plan's own
    sections IS a plan; only its card plumbing is missing. Title: the heading just above
    the first section (`# Login Plan`), else 'Plan'. Cited files: none, so nothing unchecked is
    claimed. A reply without the sections is not guessed at: None."""
    lines = (text or '').splitlines()
    in_code = {
        i
        for fence in scan_fences(lines)
        for i in range(fence['start'], (fence['end'] or len(lines) - 1) + 1)
    }
    headings = [
        m.group(2).strip()
        for i, ln in enumerate(lines)
        if i not in in_code
        for m in [_HEADING.match(ln)]
        if m
    ]
    named = [h.lower().rstrip(':') for h in headings]
    if not all(s in named for s in _PLAN_SECTIONS):
        return None
    above = named.index(next(n for n in named if n in _PLAN_SECTIONS))
    title = ' '.join(headings[above - 1].split()[:8]) if above else 'Plan'
    return {'title': title, 'cited_files': []}


def plan_fence(meta: dict) -> str:
    """The ```varic-plan block for `meta`, as the model should have written it."""
    return f'```{PLAN_TAG}\n{json.dumps(meta)}\n```'
