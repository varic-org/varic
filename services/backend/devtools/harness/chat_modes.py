"""Shared fixtures for the cloud `test_chat_modes_*` family — the LEAF of the split.

Imports nothing else from the family on purpose: everything two or more siblings need lives
here, so no sibling ever has to reach through another one.

  - `PLAN_TEXT` / `QUESTIONS_TEXT` — a plan turn and an ask turn, as the model emits them.
  - `_conv` / `_msg` / `_plan` — a conversation, a message, and a materialized plan row.
  - `_SERVICES` — `services/` on `sys.path`, which is what makes the twin assertions and the
    runner-prompt import possible. IMPORTING THIS MODULE is what performs that append, so a
    sibling that reaches the local plane must import from here rather than repeat the block.

Split out of `test_chat_modes.py` (1,508 lines). Not named `test_*`, so Django's discovery
never collects it — the same arrangement `harness_lessons.py`
already use — and nothing it holds carries a test of its own.
"""

import sys
from pathlib import Path

from .. import plans as plans_mod
from ..models import DevToolsConversation, DevToolsMessage

# The local plane, imported for the twin assertions. `services/` is on sys.path already
# (config.settings appends it for the shared cores); the orchestrator's chat/plans modules
# import no Django and no database — that is what makes this comparison possible at all.
_SERVICES = Path(__file__).resolve().parents[2]
if str(_SERVICES) not in sys.path:
    sys.path.append(str(_SERVICES))


PLAN_TEXT = """## Current state
It works like this, see `devtools/api/__init__.py`.
## Goal
It should work like that.
## Approach
1. Edit `devtools/api/__init__.py`.
## Out of scope
Everything else.
## Open questions
None.

```varic-plan
{"title": "Make it work", "cited_files": ["devtools/api/__init__.py"]}
```"""

QUESTIONS_TEXT = """I need one thing settled first.

```varic-questions
{"questions": [{"id": "q1", "text": "Which one?", "options": [
  {"id": "a", "label": "This one", "recommended": true, "evidence": "devtools/api/__init__.py"},
  {"id": "b", "label": "That one"}]}]}
```"""


def _conv(project, user):
    return DevToolsConversation.objects.create(project=project, owner=user)


def _msg(conversation, role, content):
    return DevToolsMessage.objects.create(conversation=conversation, role=role, content=content)


def _plan(project, conversation, *, content='original bytes', title='T', message_id=None):
    if message_id is None:
        message_id = str(_msg(conversation, DevToolsMessage.Role.ASSISTANT, PLAN_TEXT).id)
    return plans_mod.create_plan(
        project, conversation, message_id=message_id, title=title, content=content
    )
