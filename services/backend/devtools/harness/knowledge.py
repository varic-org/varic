"""Shared row builders for the `test_knowledge_*` family — KB v1 (VERTICALS_TO_KNOWLEDGE_PLAN §2.4).

The two ways this feature makes a knowledge row, and the reason the family can be read one
surface at a time:

  - `_rows` — the dict rows the PURE renderer takes, for the half that needs no database.
  - `_entry` — a `ProjectKnowledge` row, blessed-and-maintainer by default because that is the
    only state v1 ever injects; every sibling that asserts on injection overrides `status`
    to prove the negative.

Split out of `test_knowledge.py` (599 lines). This module is the LEAF: it imports nothing
from its own family, so no sibling can form a cycle, and it is not named `test_*`, so
Django's discovery never collects it — the arrangement `harness_lessons.py` and
`harness_chat_modes.py` already use. Neither builder carries a test of its own.
"""

from ..models import ProjectKnowledge


def _rows(*texts, start=1):
    return [{'id': start + i, 'text': t} for i, t in enumerate(texts)]


def _entry(project, user, text, **kw):
    defaults = dict(status=ProjectKnowledge.Status.BLESSED)
    defaults.update(kw)
    return ProjectKnowledge.objects.create(project=project, owner=user, text=text, **defaults)
